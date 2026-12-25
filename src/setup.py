from re import search
from setuptools import setup
import setup_translate

pkg = 'Extensions.DLNAServer'
with open('DLNAServer/__init__.py', encoding='utf-8') as f:
    version = search(r'__version__ = "([^"]+)"', f.read()).group(1)  # The version is only kept there.

setup(name='enigma2-plugin-extensions-dlnaserver',
       version=version,
       description="Shares the media of the box in the network with MiniDLNA",
       package_dir={pkg: 'DLNAServer'},
       packages=[pkg],
       package_data={pkg: ['*.png', '*.xml', 'locale/*/LC_MESSAGES/*.mo']},
       cmdclass=setup_translate.cmdclass,  # for translation
      )
