"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getEvents, streamUrl } from "@/lib/api";
import type { StreamEvent } from "@/lib/types";

export type ConnectionState = "connecting" | "open" | "reconnecting" | "failed";

const MAX_ATTEMPTS = 8;

interface Options {
  enabled: boolean;
  onEvent: (evt: StreamEvent) => void;
}

export function useJobStream(jobId: string | undefined, { enabled, onEvent }: Options) {
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [retryIn, setRetryIn] = useState<number | null>(null);
  const [nonce, setNonce] = useState(0);

  // Toujours appeler la dernière version du callback sans relancer la connexion
  const onEventRef = useRef(onEvent);
  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    if (!enabled || !jobId) return;

    let cancelled = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let countdownTimer: ReturnType<typeof setInterval> | undefined;
    let attempt = 0;

    const clearTimers = () => {
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (countdownTimer) clearInterval(countdownTimer);
      reconnectTimer = undefined;
      countdownTimer = undefined;
    };

    const scheduleReconnect = () => {
      if (cancelled) return;
      if (attempt >= MAX_ATTEMPTS) {
        setConnection("failed");
        setRetryIn(null);
        return;
      }
      const delay = Math.min(30000, 1000 * 2 ** attempt) + Math.floor(Math.random() * 300);
      attempt += 1;
      setConnection("reconnecting");
      const endAt = Date.now() + delay;
      setRetryIn(Math.ceil(delay / 1000));
      countdownTimer = setInterval(() => {
        setRetryIn(Math.max(0, Math.ceil((endAt - Date.now()) / 1000)));
      }, 250);
      reconnectTimer = setTimeout(() => {
        clearTimers();
        connect();
      }, delay);
    };

    const connect = () => {
      if (cancelled) return;
      let socket: WebSocket;
      try {
        socket = new WebSocket(streamUrl(jobId));
      } catch {
        scheduleReconnect();
        return;
      }
      ws = socket;

      socket.onopen = () => {
        if (cancelled) return;
        attempt = 0;
        setConnection("open");
        setRetryIn(null);
        // Rejoue l'historique pour combler les événements manqués (dédupliqués par seq)
        getEvents(jobId)
          .then(({ events }) => {
            if (cancelled) return;
            for (const evt of events) onEventRef.current(evt);
          })
          .catch(() => {
            // l'historique est best-effort
          });
      };

      socket.onmessage = (msg) => {
        if (cancelled) return;
        try {
          onEventRef.current(JSON.parse(msg.data) as StreamEvent);
        } catch {
          // message illisible ignoré
        }
      };

      let handled = false;
      const onDrop = () => {
        if (handled || cancelled || ws !== socket) return;
        handled = true;
        scheduleReconnect();
      };
      socket.onclose = onDrop;
      socket.onerror = onDrop;
    };

    connect();

    return () => {
      cancelled = true;
      clearTimers();
      if (ws) {
        ws.onopen = ws.onmessage = ws.onclose = ws.onerror = null;
        if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
          ws.close();
        }
      }
    };
  }, [jobId, enabled, nonce]);

  const retryNow = useCallback(() => {
    setConnection("connecting");
    setRetryIn(null);
    setNonce((n) => n + 1);
  }, []);

  return { connection, retryIn, retryNow };
}
