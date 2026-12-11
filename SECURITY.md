# Security / Segurança

Use trusted presentations only. Never run as root.
The Windows executable is not executed by PresenConvert.
Resource limits and restricted image decoders mitigate specific risks.
This application is not a sandbox or antivirus.

## Known dependency limitation

Native Linux installations use system-provided libraries.
OpenJPEG advisory OSV-2025-219 remains relevant where the
distribution has not applied the corresponding fixes.
JPEG/PNG decoder restrictions reduce exposure in protected
paths but do not guarantee elimination of all reachable risks.

Keep your operating system and dependencies updated.

Reference:
https://osv.dev/vulnerability/OSV-2025-219

## Reporting vulnerabilities

Use GitHub private vulnerability reporting:
https://github.com/tbernardes83/presenconvert-release/security/advisories/new

Do not publish exploit details, private presentations,
personal logs or credentials in public issues.
