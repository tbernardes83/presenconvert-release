# RC3 — licenças e redistribuição

MIT aplica-se apenas ao código próprio. Esta construção privada usa FFmpeg
9.0.3 compilado de fonte oficial assinada, sem --enable-gpl, --enable-nonfree
ou --enable-version3; o script verifica a declaração LGPL do executável.
A fonte assinada, configuração, licença e hashes ficam em BUILD-MANIFEST/
ffmpeg-source. Isso não encerra obrigações de LAME, Qt/PySide6/Shiboken,
bibliotecas LGPL e demais componentes. Verifique licenças e fontes exatas,
incluindo as bibliotecas estáticas/transitivas, e a possibilidade de
substituição/relinking, antes de redistribuir.

payload.cdx.json é inventário CycloneDX 1.6 de arquivos do AppDir
pré-empacotamento, mais runtime separado, não SBOM de componentes
resolvidos. O próprio inventário não pode incluir seu próprio hash.
O manifesto inclui metadados de construção, não afirma que todos os
pacotes de build são redistribuídos. A ausência de textos de licença
é registrada; presença de textos não equivale a conformidade.

Não publique o AppImage até validação de licenças, fontes e vulnerabilidades.
