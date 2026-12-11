"""Construye exe/dist/Umbra.exe con PyInstaller.

    <python con requirements.txt y pyinstaller> exe/construir.py

El código del análisis NO se compila dentro del .exe como módulos: va como copia de arranque en
'codigo/' y en marcha se carga desde %LOCALAPPDATA%\\Umbra\\codigo, que el coordinador
mantiene al día. Por eso aquí se buscan todas las librerías que ese código importa (incluidas las
importaciones dentro de funciones) y se meten como hidden-import."""
import ast
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BUILD = HERE / 'build'
sys.path.insert(0, str(ROOT))
from local_panel.cluster import code_snapshot  # noqa: E402

OWN = {'kepler_detector', 'local_panel', 'tests'}
SKIP = {'tensorflow', 'keras', 'tkinter', 'IPython', 'pytest', 'torch'}  # La CNN la calcula el coordinador.
COLLECT = ('astropy', 'lightkurve', 'sklearn', 'astroquery', 'pyvo', 'scipy', 'matplotlib', 'pandas')


def imported_modules(files):
    own = OWN | {Path(name).stem for name in files if '/' not in name and name.endswith('.py')}
    found = set()
    for name, content in files.items():
        if not name.endswith('.py'):
            continue
        try:
            tree = ast.parse(content)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module)
    return sorted(m for m in found if m.split('.')[0] not in own and m.split('.')[0] not in SKIP)


def importable(module):
    import importlib.util
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def main():
    files = code_snapshot(ROOT)
    shutil.rmtree(BUILD, ignore_errors=True)
    code = BUILD / 'codigo'
    for name, content in files.items():
        path = code / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    modules = [m for m in imported_modules(files) if importable(m)]
    print(f'{len(files)} archivos de código; {len(modules)} módulos importados por el análisis')
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile', '--windowed', '--icon', str(HERE / 'umbra.ico'),
               '--name', 'Umbra', '--distpath', str(HERE / 'dist'), '--workpath', str(BUILD / 'work'),
               '--specpath', str(BUILD), '--add-data', f'{code}{";" if sys.platform == "win32" else ":"}codigo']
    sep = ';' if sys.platform == 'win32' else ':'
    static = ROOT / 'local_panel' / 'static'
    command += ['--add-data', f'{HERE / "ui"}{sep}ui',                      # Panel del voluntario
                '--add-data', f'{static / "sky.js"}{sep}ui_static',
                '--add-data', f'{static / "favicon.svg"}{sep}ui_static',
                '--add-data', f'{static / "fonts"}{sep}ui_static/fonts',
                '--hidden-import', 'panel_umbra', '--paths', str(HERE),
                # Ventana de escritorio (WebView2) e icono junto al reloj.
                '--collect-all', 'webview', '--hidden-import', 'clr', '--hidden-import', 'pystray._win32']
    for module in modules:
        command += ['--hidden-import', module]
    for package in COLLECT:
        if importable(package):
            command += ['--collect-all', package]
    for module in SKIP:
        command += ['--exclude-module', module]
    command.append(str(HERE / 'lanzador.py'))
    subprocess.run(command, check=True)
    print('Listo:', HERE / 'dist' / 'Umbra.exe')


if __name__ == '__main__':
    main()
