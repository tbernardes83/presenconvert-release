# Third-party licensing / Licenças de terceiros

Preliminary inventory, not legal clearance. Native packages refer to
system-managed dependencies. The AppImage redistributes actual binaries
and transitive libraries; their exact versions, notices and source
obligations must be assessed from the completed build.

| Component | License family (preliminary) | Upstream evidence |
|---|---|---|
| Python | PSF | https://docs.python.org/3/license.html |
| Pillow | HPND family | https://pillow.readthedocs.io/en/stable/about.html |
| CairoSVG | LGPL | https://cairosvg.org/ |
| defusedxml | PSF | https://github.com/tiran/defusedxml |
| ReportLab | BSD | https://pypi.org/project/reportlab/ |
| Qt/PySide6/Shiboken | LGPLv3/GPL/commercial, module-dependent | https://doc.qt.io/qt-6/licensing.html ; https://doc.qt.io/qtforpython-6/licenses.html |
| Cairo | LGPL/MPL options | https://www.cairographics.org/ |
| libarchive | BSD family | https://www.libarchive.org/ |
| FFmpeg/FFprobe | LGPL/GPL depending on build; inspect nonfree flags | https://ffmpeg.org/legal.html |
| Shapely | BSD family | https://github.com/shapely/shapely |
| GEOS | LGPL | https://libgeos.org/ |
| NumPy | BSD family; bundled code varies | https://numpy.org/doc/stable/license.html |
| DejaVu fonts | Font licenses and notices | https://dejavu-fonts.github.io/License.html |
| PyInstaller | GPL exception and some Apache files; check exact release | https://pyinstaller.org/en/stable/license.html |
| AppImage tooling/runtime | Check exact release and included libraries | https://github.com/AppImage/type2-runtime ; https://github.com/AppImage/appimagetool |

## Required for binary redistribution

- Record exact build versions, binary dependencies, hashes and license texts.
- Review Qt modules and LGPL obligations, including replacement/relinking
  and corresponding source provisions where applicable.
- Examine FFmpeg configuration and source correspondence, including codecs
  and the terms applicable to the distributed build.
- Check wheel-bundled GEOS, NumPy/BLAS, native libraries, fonts and runtime.
- Review PyInstaller's exception for the actual pinned release.
- Keep third-party notices and meet all relevant redistribution obligations.
- Review project name/trademark and rights in all included assets.

The approved MIT license for original project code does not relicense any
third-party component. Bundled binary clearance remains pending. See packaging/LICENSE-NOTES.md.
