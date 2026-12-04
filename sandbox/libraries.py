# sandbox/libraries.py
"""Liste des bibliothèques disponibles dans l'image sandbox et détection
statique des imports manquants."""
import ast
import sys

# nom d'import -> nom pip
AVAILABLE_LIBRARIES: dict[str, str] = {
    "pandas": "pandas",
    "numpy": "numpy",
    "matplotlib": "matplotlib",
    "seaborn": "seaborn",
    "scipy": "scipy",
    "sklearn": "scikit-learn",
    "statsmodels": "statsmodels",
    "openpyxl": "openpyxl",
    "xlrd": "xlrd",
    "pyarrow": "pyarrow",
    "tabulate": "tabulate",
    "dateutil": "python-dateutil",
    "pytz": "pytz",
    "chardet": "chardet",
    "sympy": "sympy",
    "networkx": "networkx",
    "joblib": "joblib",
    "PIL": "pillow",
    "xlsxwriter": "xlsxwriter",
    "unidecode": "unidecode",
}


def available_libraries_prompt() -> str:
    """Texte (français) listant les bibliothèques autorisées."""
    noms = ", ".join(sorted(AVAILABLE_LIBRARIES))
    return (
        f"Bibliothèques disponibles (nom d'import) : {noms}, "
        "ainsi que la bibliothèque standard Python. N'importe aucune autre bibliothèque."
    )


def find_missing_imports(code: str) -> list[str]:
    """Retourne les modules importés (niveau racine) absents de la stdlib et
    de AVAILABLE_LIBRARIES. SyntaxError -> []."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    manquants: list[str] = []
    for node in ast.walk(tree):
        noms: list[str] = []
        if isinstance(node, ast.Import):
            noms = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                noms = [node.module.split(".")[0]]
        for n in noms:
            if n in sys.stdlib_module_names or n in AVAILABLE_LIBRARIES:
                continue
            if n not in manquants:
                manquants.append(n)
    return manquants
