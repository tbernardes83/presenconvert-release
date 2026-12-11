# PresenConvert 1.0.0-rc.6


**Candidata de migração:** o pacote nativo e os comandos principais agora usam `presenconvert`. Os comandos antigos e locais de dados permanecem compatíveis. Consulte [migração](docs/MIGRATION.md).

**Candidata pública à versão 1.0.0 para Linux nativo.**

Conversor local de apresentações portáteis Prezi Classic compatíveis.
O programa lê o arquivo 7z embutido; não executa o EXE do Windows.

## Funcionalidades

- HTML5 autocontido com navegação e vídeos incorporados; PDF estático em Full HD.
- MP4 e áudios originais preservados; MP3 extraídos por FFmpeg.
- Relatório JSON com mapeamento, avisos, inventário e hashes.
- Processamento em lote, cancelamento, histórico e logs locais.
- Desempenho automático (até quatro trabalhadores no Linux nativo) ou manual.
- Processamento offline; sem telemetria.

## Compatibilidade e segurança

Não é um conversor universal de Prezi. Use somente arquivos confiáveis.
Não é sandbox ou antivírus. PDFs não reproduzem vídeos. HTMLs grandes
podem exigir muita RAM no navegador. Não há versão Android nesta candidata.
A distribuição de binários AppImage não integra esta publicação.

## Instalação

O pacote nativo destina-se ao Arch Linux e Manjaro via AUR.
Em outra distribuição Linux, consulte os requisitos antes de usar
`bash install.sh` (venv, sem sudo para pip). Execute `./launch.sh`.

A instalação e construção podem usar rede para obter dependências;
a conversão é local.

## Uso

Adicione apresentações EXE, escolha os formatos e destino, depois converta.
Uma subpasta nova preserva resultados anteriores. O botão Desempenho
mostra CPU/RAM e permite selecionar o limite de trabalhadores.
Sobre informa a versão completa e os créditos. Histórico e Logs
possuem controles independentes de limpeza permanente.

## Testes

`python -m unittest discover -s . -p 'test_*.py'`
`python portable_main.py --self-test` (Qt, FFmpeg e bibliotecas nativas).
`presenconvert-benchmark --help` no pacote nativo.

## Metodologia de desenvolvimento

O PresenConvert foi concebido e desenvolvido por meio de uma metodologia
colaborativa entre inteligência humana e inteligência artificial.

**Thiago Bernardes** — idealização, gestão e orquestração do projeto,
definição de requisitos, direcionamento estratégico, decisões de engenharia,
testes no ambiente real e aprovação das versões.

**ChatGPT (OpenAI)** — agente de desenvolvimento utilizado para implementar
o código-fonte, elaborar testes automatizados, investigar e corrigir falhas,
otimizar o desempenho e produzir documentação técnica, sob orientação e
supervisão humana.

Projeto independente, sem vínculo institucional, patrocínio ou endosso da
Prezi ou da OpenAI. Os créditos descrevem o processo de desenvolvimento;
não constituem determinação de titularidade jurídica.

## Licenciamento

O código próprio está sob a [licença MIT](LICENSE), aprovada pelo gestor em
07/12/2026. As dependências mantêm suas licenças. A redistribuição de binários exige revisão separada de conformidade.
Consulte [auditoria](docs/RELEASE-GATES.md), [licenças](THIRD_PARTY_LICENSES.md)
e [segurança](SECURITY.md). [English](README.md).
