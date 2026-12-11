"""Adaptação de execução portátil; nenhuma alteração no algoritmo de conversão."""
import ctypes.util
import os
from pathlib import Path
import sys


def setup_native():
    if not getattr(sys, 'frozen', False):
        return
    root = Path(sys._MEIPASS)
    # Set before importing Qt/Cairo; children inherit the same configuration.
    config = root / 'fontconfig' / 'fonts.conf'
    if not config.is_file():
        raise FileNotFoundError(f'Portable Fontconfig configuration missing: {config}')
    if os.environ.get('PREZI_FONTCONFIG_ACTIVE') != '1':
        for key in ('FONTCONFIG_FILE', 'FONTCONFIG_PATH'):
            original_key = 'PREZI_ORIGINAL_' + key
            if key in os.environ:
                os.environ[original_key] = os.environ[key]
            else:
                os.environ.pop(original_key, None)
        os.environ['PREZI_FONTCONFIG_ACTIVE'] = '1'
    os.environ['FONTCONFIG_FILE'] = str(config)
    os.environ['FONTCONFIG_PATH'] = str(config.parent)
    original = ctypes.util.find_library
    names = {'archive': 'libarchive.so.13', 'cairo': 'libcairo.so.2',
             'cairo-2': 'libcairo.so.2', 'libcairo-2': 'libcairo.so.2'}
    def find(name):
        if name in names:
            candidate = root / names[name]
            if candidate.is_file():
                return str(candidate)
        return original(name)
    ctypes.util.find_library = find


def host_environment():
    """Não vazar bibliotecas Qt/PyInstaller para o gerenciador de arquivos."""
    env = os.environ.copy()
    original = env.pop('LD_LIBRARY_PATH_ORIG', None)
    if original:
        env['LD_LIBRARY_PATH'] = original
    else:
        env.pop('LD_LIBRARY_PATH', None)
    for key in ('QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'QML2_IMPORT_PATH',
                'QML_IMPORT_PATH', 'QT_QPA_PLATFORM', 'PYTHONHOME', 'PYTHONPATH'):
        env.pop(key, None)
    if env.pop('PREZI_FONTCONFIG_ACTIVE', None) == '1':
        for key in ('FONTCONFIG_FILE', 'FONTCONFIG_PATH'):
            original_key = 'PREZI_ORIGINAL_' + key
            if original_key in env:
                env[key] = env.pop(original_key)
            else:
                env.pop(key, None)
    if env.get('PREZI_ORIGINAL_PATH') is not None:
        env['PATH'] = env['PREZI_ORIGINAL_PATH']
    return env
