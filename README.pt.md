<p align="center">
  <img src="iphone_fotos/resources/icon.png" width="120" alt="gallery191">
</p>

<h1 align="center">gallery191</h1>

<p align="center">
  <b>As tuas fotos, por álbuns e pelo mundo.</b><br>
  Vê o que tens no iPhone, exporta só o que escolheres e gera um mapa das tuas viagens.<br>
  Windows · Linux
</p>

<p align="center"><a href="README.md">English</a> · <b>Português</b></p>

<p align="center">
  <img src="docs/mapa-noite.png" width="780" alt="Mapa interativo das fotos">
</p>

> Todas as imagens deste README usam **dados de exemplo inventados**. A app corre inteiramente no teu computador:
> as fotos e a sua localização nunca são enviadas para lado nenhum.

## O que faz

- **Vê antes de copiar.** Liga o iPhone por cabo e as fotos aparecem em segundos, com miniaturas, sem esperar por backups.
- **Escolhe o que queres:** uma foto, várias, um álbum ou tudo. Os álbuns do iPhone viram pastas.
- **Mantém as datas.** Cada ficheiro fica com a data em que foi tirado; Live Photos levam o vídeo junto.
- **Exportação segura.** Não duplica se repetires, escreve um `manifesto.csv` com SHA-256 e o iPhone nunca é alterado (só leitura).
- **Vê o resultado por álbuns** dentro da app, no fim da exportação.
- **Mapa das fotos, offline.** Grupos de fotos com miniatura, países visitados realçados e os sítios mais fotografados com nome.
- **Imagem do mapa** para imprimir (A4/A3 a 300 dpi) ou usar como fundo de ecrã (Full HD, 4K), nos estilos *Papel*, *Noite* e *Minimal*.

<p align="center">
  <img src="docs/cartaz-noite.jpg" width="31%" alt="Cartaz, estilo Noite">
  <img src="docs/cartaz-papel.jpg" width="31%" alt="Cartaz, estilo Papel">
  <img src="docs/fundo-ecra-noite.jpg" width="31%" alt="Fundo de ecrã, estilo Noite">
</p>

## Instalar

### Windows

1. Instala a app **Apple Devices** (Microsoft Store) ou o **iTunes**. Fornecem o serviço USB da Apple, que não pode ser
   distribuído com a app. O instalador do gallery191 avisa se faltar e oferece abrir a Store.
2. Descarrega o `gallery191-Setup-x.y.z.exe` na página de [Releases](https://github.com/lp19/gallery191/releases) e corre-o.
   Traz tudo o resto. (Gerado pelo workflow [`release.yml`](.github/workflows/release.yml).)

Para correr a partir do código, com [Python 3.12+](https://www.python.org/downloads/):
```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python gallery191
```

### Linux

**Já pronto:** descarrega o `gallery191-x.y.z-linux-x86_64.tar.gz` em [Releases](https://github.com/lp19/gallery191/releases) e depois:
```bash
sudo apt install usbmuxd                                  # Debian, Ubuntu, Kali
tar xzf gallery191-*-linux-x86_64.tar.gz && ./gallery191/gallery191
```

**A partir do código:**
```bash
sudo apt install usbmuxd python3-venv python3-pyqt5      # Debian, Ubuntu, Kali
git clone https://github.com/lp19/gallery191.git && cd gallery191
python3 -m venv --system-site-packages .venv
.venv/bin/pip install -r requirements.txt
./gallery191                                              # abre a interface gráfica
```

O arranque `./gallery191` usa sozinho o `.venv`. Em Fedora/Arch, instala `usbmuxd` e o PyQt5 com o gestor de pacotes da distribuição.

### Primeira ligação

Liga o iPhone por cabo, desbloqueia-o e toca em **Confiar neste computador**. Se o backup do iPhone tiver palavra-passe
(backup encriptado), a app pede-a só quando precisar de abrir o backup. É a tua palavra-passe do iTunes/Finder e não pode
ser recuperada se a perderes.

## Como funciona

1. **Ver já (USB).** Ao ligar, as fotos aparecem logo, por ano e mês.
2. **Álbuns (em segundo plano).** Faz-se um backup incremental; no fim, a vista passa a ter os álbuns reais e a tua
   seleção mantém-se.
3. **Escolha.** Árvore de álbuns e grelha de miniaturas. Marcar um álbum copia as suas fotos para a pasta desse álbum;
   marcar uma foto em *Todas as fotos* copia-a para todos os álbuns a que pertence.
4. **Exportação.** Copia a seleção, acerta as datas e escreve o `manifesto.csv`.
5. **Mapa.** Arrasta, faz zoom com a roda e clica num grupo para ver e marcar essas fotos. O estilo muda no seletor
   *Estilo*. As fotos só no iCloud aparecem a cinzento e não se podem exportar.

## Linha de comandos

```bash
gallery191                                              # interface gráfica
gallery191 --usb --listar                               # ver os álbuns direto do iPhone
gallery191 --backup ~/iPhoneBackup/<UDID> --listar
gallery191 --saida ~/Fotos --album "Férias" --album "Viagens/Itália"
gallery191 --saida ~/Fotos                              # tudo
gallery191 --help                                       # todas as opções
```

## Estado do projeto

- Testado em **Linux** (Kali), com um iPhone real e com backups sintéticos.
- **Windows:** o instalador e o workflow ainda não foram testados num Windows real. Relatos e correções são bem-vindos.
- **macOS:** deve funcionar a partir do código (o serviço USB já vem no sistema), mas não foi testado.
- O gallery191 não é afiliado à Apple. iPhone e iTunes são marcas da Apple Inc.

## Desenvolvimento

```bash
.venv/bin/python -I -m unittest discover -s tests       # testes
.venv/bin/python -I tests/smoke_gui.py                  # interface sem ecrã
.venv/bin/python -I tests/smoke_gui_quick.py            # as duas fases (USB simulado)
.venv/bin/python gallery191 --self-test                 # confirma dependências (também corre no .exe)
pyinstaller packaging/iphone_fotos.spec                 # executável; instalador: ISCC packaging/installer.iss
```

Estrutura: `iphone_fotos/` (código), `iphone_fotos/gui/` (interface e mapa), `packaging/` (PyInstaller e Inno Setup),
`tools/` (geração do mapa de base e do ícone), `tests/`. O script original está em `legacy/`.

## Créditos e licenças

- Código: [MIT](LICENSE).
- Mapa de base: [Natural Earth](https://www.naturalearthdata.com), domínio público (`tools/build_basemap.py` regenera-o).
- Tipo de letra: [Lato](https://www.latofonts.com), SIL Open Font License (`iphone_fotos/resources/fonts/OFL.txt`).
- Ligação ao iPhone: [pymobiledevice3](https://github.com/doronz88/pymobiledevice3).
