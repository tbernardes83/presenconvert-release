# PresenConvert 1.0.0-rc.6


**Migration candidate:** the native package and primary commands now use `presenconvert`. Legacy commands and data locations remain compatible. See [migration](docs/MIGRATION.md).

**Public source release candidate for native Linux.**

Local converter for supported portable Prezi Classic presentations.
It reads the embedded 7z archive without executing the Windows EXE.

## Features

- Self-contained HTML5 with navigation and original embedded videos; static Full HD PDF.
- Original video/audio files and FFmpeg-derived MP3.
- JSON mapping, warnings, inventory and hashes.
- Batch processing, cancellation, local history and logs.
- Automatic or manual concurrency (up to four workers on native Linux).
- Offline conversion; no telemetry.

## Compatibility and safety

Not a universal Prezi converter. Use trusted files only; this is not a
sandbox or antivirus. PDF does not play video. Large HTML files may
require substantial browser memory. Android is not included.
Portable binary distribution is not part of this release.

## Installation

The native package is intended for Arch Linux and Manjaro via the AUR. On other Linux distributions,
install dependencies and run `bash install.sh` in a dedicated directory
(no sudo for pip); start with `./launch.sh`.  Installation/build may
need internet; conversion is local.

## Usage

Add EXE files, select formats and destination, then convert. A fresh
subfolder protects previous results. Performance settings show detected
resources and worker limits. About displays the complete version and
credits. History and Logs have independent permanent deletion controls.

## Tests

`python -m unittest discover -s . -p 'test_*.py'`
`python portable_main.py --self-test` (requires Qt, FFmpeg and native libraries).
`presenconvert-benchmark --help` for the native package.

## Development methodology

PresenConvert was conceived and developed through a collaborative
methodology combining human and artificial intelligence.

**Thiago Bernardes** — project creator, manager and orchestrator;
requirements definition, strategic direction, engineering decisions,
real-world testing and release approval.

**ChatGPT (OpenAI)** — AI development agent used to implement source code,
develop automated tests, investigate and fix defects, optimize performance
and produce technical documentation under human direction and supervision.

Independent project, not affiliated with, sponsored or endorsed by Prezi
or OpenAI. Credits describe the development process and do not determine
legal ownership.

## Licensing

Original project code is licensed under [MIT](LICENSE), approved by the project
manager on 2026-12-07. Third-party components retain their own licenses.
Portable binary redistribution requires separate compliance review.
See [release gates](docs/RELEASE-GATES.md), [licensing](THIRD_PARTY_LICENSES.md)
and [security](SECURITY.md). [Português](README.pt-BR.md).
