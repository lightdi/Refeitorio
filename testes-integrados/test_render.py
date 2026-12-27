"""O ambiente de teste do Render (spec 032): as duas imagens no Docker local.

Os pedidos chegam como no Render: HTTP na porta definida por ele, com o endereço público
no Host e `X-Forwarded-Proto: https`. Só o terminal passa por uma borda com HTTPS, porque
ele recusa servidor sem. Rede, contêineres, imagens e banco são só deste arquivo.
"""

import base64
import json
import re
import secrets
import signal
import socket
import subprocess
import urllib.request
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urlencode, urljoin

import pytest
from apoio import RAIZ, esperar, porta_livre

NOME = "refeitorio-render"
ENDERECO = "refeitorio-exemplo.onrender.com"
PORTA = "10000"  # a que o Render define
BANCO, BORDA = f"{NOME}-banco", f"{NOME}-borda"
CERTIFICADO = "/data/caddy/pki/authorities/local/root.crt"

# Com os símbolos que costumam se perder no caminho até o Caddy.
SENHA_DO_TERMINAL = 'Exemplo $1 "aspas" ' + secrets.token_hex(8)
DO_TERMINAL = {
    "PORT": PORTA, "ACESSO_USUARIO": "visita", "ACESSO_SENHA": SENHA_DO_TERMINAL,
}
DO_SERVIDOR = {
    "PORT": PORTA,
    "RENDER_EXTERNAL_HOSTNAME": ENDERECO,
    "CHAVE_SECRETA": secrets.token_urlsafe(50),
    "BANCO_HOST": BANCO,
    "BANCO_PORTA": "5432",
    "BANCO_NOME": "refeitorio",
    "BANCO_USUARIO": "refeitorio",
    "BANCO_SENHA": secrets.token_hex(16),
    "ADMIN_USUARIO": "responsavel",
    "ADMIN_SENHA": "Exemplo $1 " + secrets.token_hex(8),
}
VARIAVEIS = {"servidor": DO_SERVIDOR, "terminal": DO_TERMINAL}
OBRIGATORIAS = {
    "servidor": ("ADMIN_USUARIO", "ADMIN_SENHA", "CHAVE_SECRETA", "BANCO_SENHA"),
    "terminal": ("ACESSO_USUARIO", "ACESSO_SENHA"),
}


def docker(*argumentos, prazo=60, conferir=True):
    fim = subprocess.run(
        ["docker", *map(str, argumentos)], stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=prazo,
    )
    if conferir:
        assert fim.returncode == 0, f"docker {argumentos[0]}: {fim.stderr[-3000:]}"
    return fim


def como_opcoes(variaveis):
    return [parte for par in variaveis.items() for parte in ("-e", "=".join(par))]


def com_arquivo(campos, jpeg):
    """O corpo multipart e o tipo dele."""
    divisa = secrets.token_hex(16)
    partes = [
        f'--{divisa}\r\nContent-Disposition: form-data; name="{nome}"\r\n\r\n{valor}\r\n'
        for nome, valor in campos.items()
    ]
    partes.append(
        f'--{divisa}\r\nContent-Disposition: form-data; name="arquivo"; '
        'filename="exemplo.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
    )
    corpo = "".join(partes).encode() + jpeg + f"\r\n--{divisa}--\r\n".encode()
    return corpo, f"multipart/form-data; boundary={divisa}"


class Navegador:
    """Guarda os cookies e segue os desvios. O erro HTTP volta como resposta."""

    def __init__(self, porta, acesso=None):
        self.base = f"http://127.0.0.1:{porta}"
        self._cabecalhos = {"Host": ENDERECO, "X-Forwarded-Proto": "https"}
        if acesso:
            cifrado = base64.b64encode(":".join(acesso).encode()).decode()
            self._cabecalhos["Authorization"] = f"Basic {cifrado}"
        self._abridor = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(CookieJar()),
        )

    def pedir(self, rota, corpo=None, **cabecalhos):
        """(situação, tipo, conteúdo, endereço final)"""
        pedido = urllib.request.Request(
            self.base + rota, corpo, self._cabecalhos | cabecalhos
        )
        try:
            resposta = self._abridor.open(pedido, timeout=15)
        except HTTPError as erro:
            resposta = erro
        with resposta:
            return (
                resposta.status, resposta.headers.get("Content-Type", ""),
                resposta.read(), resposta.url.removeprefix(self.base),
            )

    def ler(self, rota):
        situacao, _, conteudo, _ = self.pedir(rota)
        assert situacao == 200, f"{rota}: {situacao}"
        return conteudo.decode()

    def enviar_formulario(self, pagina, rota=None, jpeg=None, **campos):
        """Como o navegador: o campo escondido da página e a origem com https.

        `jpeg` é o conteúdo do campo `arquivo`, quando o formulário tem um.
        """
        prova = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', self.ler(pagina))
        campos = {"csrfmiddlewaretoken": prova[1]} | campos
        corpo, tipo = urlencode(campos).encode(), "application/x-www-form-urlencoded"
        if jpeg is not None:
            corpo, tipo = com_arquivo(campos, jpeg)
        return self.pedir(
            rota or pagina, corpo, Origin=f"https://{ENDERECO}",
            Referer=f"https://{ENDERECO}{pagina}", **{"Content-Type": tipo},
        )

    def entrar(self, senha):
        """Se o servidor aceitou o superusuário e abriu o painel."""
        situacao, _, _, onde = self.enviar_formulario(
            "/entrar/", usuario=DO_SERVIDOR["ADMIN_USUARIO"], senha=senha
        )
        return situacao == 200 and onde == "/"


class Conteiner:
    """Um serviço do Render. Recriar usa a mesma porta e o mesmo nome na rede."""

    def __init__(self, servico, nome=None):
        self.nome = f"{NOME}-{nome or servico}"
        self.imagem = f"{NOME}-{servico}"
        self.porta = porta_livre()

    def subir(self, variaveis, *opcoes, copiar=None):
        docker("rm", "-f", "-v", self.nome, conferir=False)
        docker(
            "create", "--name", self.nome, "--network", NOME,
            "-p", f"127.0.0.1:{self.porta}:{PORTA}", *opcoes,
            *como_opcoes(variaveis), self.imagem,
        )
        if copiar:
            docker("cp", copiar[0], f"{self.nome}:{copiar[1]}")
        docker("start", self.nome)
        esperar(self._no_ar, f"{self.nome} no ar", prazo=60)
        return self

    def _no_ar(self):
        estado = docker("inspect", "-f", "{{.State.Status}}", self.nome).stdout.strip()
        if estado != "running":
            log = docker("logs", self.nome)
            pytest.fail(f"{self.nome} parou: {(log.stdout + log.stderr)[-3000:]}")
        try:
            return Navegador(self.porta).pedir("/saude/")[0] == 200
        except OSError:
            return False


def consultar(sql):
    saida = docker("exec", BANCO, "psql", "-U", "refeitorio", "-At", "-c", sql).stdout
    return [tuple(linha.split("|")) for linha in saida.splitlines()]


def apagar_tudo():
    filtro = ("--filter", f"name=^/?{NOME}-")
    if sobras := docker("ps", "-aq", *filtro).stdout.split():
        docker("rm", "-f", "-v", *sobras)
    docker("network", "rm", NOME, conferir=False)
    docker("rmi", "-f", *(f"{NOME}-{servico}" for servico in VARIAVEIS), conferir=False)


@pytest.fixture(scope="module")
def imagens():
    # Encerrar o roteiro também passa pela limpeza do fim.
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    trava = socket.socket(socket.AF_UNIX)
    try:
        trava.bind(f"\0{NOME}")
    except OSError:
        pytest.exit("Já há um teste do Render rodando nesta máquina.", returncode=1)
    try:
        apagar_tudo()  # sobra de um teste morto à força
        for servico in VARIAVEIS:
            docker(
                "build", "-f", RAIZ / f"render/{servico}/Dockerfile",
                "-t", f"{NOME}-{servico}", RAIZ, prazo=600,
            )
        docker("network", "create", NOME)
        yield
    finally:
        apagar_tudo()
        trava.close()


@pytest.fixture(scope="module")
def servidor(imagens):
    docker(
        "run", "-d", "--name", BANCO, "--network", NOME,
        "--tmpfs", "/var/lib/postgresql/data",
        "-e", "POSTGRES_USER=refeitorio", "-e", "POSTGRES_DB=refeitorio",
        "-e", f"POSTGRES_PASSWORD={DO_SERVIDOR['BANCO_SENHA']}", "postgres:17",
    )
    # Por TCP: na criação do banco, o servidor provisório só atende pelo socket.
    pronto = ("exec", BANCO, "pg_isready", "-h", "127.0.0.1", "-U", "refeitorio")
    esperar(lambda: docker(*pronto, conferir=False).returncode == 0, "banco no ar")
    return Conteiner("servidor").subir(DO_SERVIDOR)


@pytest.fixture(scope="module")
def terminal(imagens):
    """Sem token, como na primeira vez que o responsável cria o ambiente."""
    return Conteiner("terminal").subir(DO_TERMINAL)


@pytest.fixture
def borda(servidor, tmp_path):
    """O HTTPS que termina no Render. Devolve o certificado em que confiar."""
    docker(
        "run", "-d", "--name", BORDA, "--network", NOME, "--network-alias", ENDERECO,
        "caddy:2", "caddy", "reverse-proxy", "--internal-certs",
        "--from", f"https://{ENDERECO}", "--to", f"{servidor.nome}:{PORTA}",
    )
    copia = tmp_path / "borda.crt"
    copiar = ("cp", f"{BORDA}:{CERTIFICADO}", copia)
    esperar(lambda: docker(*copiar, conferir=False).returncode == 0, "certificado da borda")
    copia.chmod(0o644)  # o contêiner do terminal roda sem root
    return copia


@pytest.mark.parametrize(
    ("servico", "tela", "acesso"),
    [
        ("servidor", "/entrar/", None),
        ("terminal", "/", ("visita", SENHA_DO_TERMINAL)),
    ],
    ids=["servidor", "terminal"],
)
def test_ca01_saude_responde_e_a_tela_abre_com_estilo_e_imagens(
    request, servico, tela, acesso
):
    porta = request.getfixturevalue(servico).porta
    assert Navegador(porta).pedir("/saude/")[0] == 200

    navegador = Navegador(porta, acesso)
    arquivos = set(re.findall(r'(?:src|href)="(/static/[^"]+)"', navegador.ler(tela)))
    assert {arquivo.rsplit(".", 1)[1] for arquivo in arquivos} >= {"css", "jpg"}
    tipos = {"css": "text/css", "jpg": "image/jpeg"}
    fontes = set()
    for arquivo in arquivos:
        situacao, tipo, conteudo, _ = navegador.pedir(arquivo)
        assert (situacao, bool(conteudo)) == (200, True), arquivo
        extensao = arquivo.rsplit(".", 1)[1]
        assert tipo.startswith(tipos.get(extensao, "")), arquivo
        if extensao == "css":
            fontes |= {
                urljoin(arquivo, fonte)
                for fonte in re.findall(r'url\("([^"]+\.woff2)"\)', conteudo.decode())
            }
    assert fontes
    assert {fonte: navegador.pedir(fonte)[0] for fonte in fontes} == dict.fromkeys(fontes, 200)


@pytest.mark.parametrize(
    "acesso",
    [None, ("visita", "senha-errada"), ("outra-pessoa", SENHA_DO_TERMINAL)],
    ids=["sem-senha", "senha-errada", "usuario-errado"],
)
def test_ca02_sem_a_senha_certa_so_a_saude_responde(terminal, acesso):
    fechados = [
        "/", "/relogio", "/api/turmas", "/api/cardapio", "/static/tela.css",
        "/static/logo.jpg", "/nao-existe",
        # Vizinhos do único endereço aberto.
        "/saude/outra", "/saude/../api/turmas", "/saude/%2e%2e/api/turmas",
    ]
    navegador = Navegador(terminal.porta, acesso)

    respostas = {rota: navegador.pedir(rota)[0] for rota in fechados}
    respostas["POST"] = navegador.pedir(
        "/api/registros", b'{"matricula": "FICT0101", "vai_comer": true}',
        **{"Content-Type": "application/json"},
    )[0]

    assert respostas == dict.fromkeys([*fechados, "POST"], 401)
    assert navegador.pedir("/saude/")[0] == 200
    com_senha = Navegador(terminal.porta, ("visita", SENHA_DO_TERMINAL))
    assert com_senha.pedir("/api/turmas")[0] == 200


@pytest.mark.parametrize("valor", [None, ""], ids=["ausente", "vazia"])
@pytest.mark.parametrize(
    ("servico", "falta"),
    [(servico, nome) for servico, nomes in OBRIGATORIAS.items() for nome in nomes],
)
def test_ca03_sem_variavel_obrigatoria_nao_sobe_e_diz_qual_falta(
    imagens, servico, falta, valor
):
    variaveis = {k: v for k, v in VARIAVEIS[servico].items() if k != falta}
    if valor is not None:
        variaveis[falta] = valor
    nome = f"{NOME}-sem-variavel"
    try:
        # Sem rede: a falta aparece antes de qualquer conversa com o banco.
        docker(
            "run", "-d", "--name", nome, "--network", "none",
            *como_opcoes(variaveis), f"{NOME}-{servico}",
        )
        estado = ("inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}", nome)
        esperar(
            lambda: docker(*estado).stdout.startswith("exited"),
            f"o contêiner parar sem {falta}", prazo=15,
        )
        codigo = docker(*estado).stdout.split()[1]
        saida = docker("logs", nome)
    finally:
        docker("rm", "-f", "-v", nome, conferir=False)

    log = saida.stdout + saida.stderr
    assert codigo != "0"
    citadas = {n for n in OBRIGATORIAS[servico] if re.search(rf"\b{n}\b", log)}
    assert citadas == {falta}, log[-2000:]


def test_ca03_limite_entrar_funciona_so_pelo_endereco_https_do_render(servidor):
    assert Navegador(servidor.porta).entrar(DO_SERVIDOR["ADMIN_SENHA"])
    assert not Navegador(servidor.porta).entrar("senha-errada")
    outro = Navegador(servidor.porta).pedir("/entrar/", Host="outro.example.com")
    assert outro[0] == 400


def test_ca01_foto_do_cardapio_e_salva_e_abre_para_quem_entrou(servidor):
    # O Pillow só existe na imagem do servidor.
    gerar = (
        "import base64, io; from PIL import Image; saida = io.BytesIO(); "
        "Image.new('RGB', (64, 48), 'orange').save(saida, 'JPEG'); "
        "print(base64.b64encode(saida.getvalue()).decode())"
    )
    jpeg = base64.b64decode(docker("exec", servidor.nome, "python", "-c", gerar).stdout)
    responsavel = Navegador(servidor.porta)
    assert responsavel.entrar(DO_SERVIDOR["ADMIN_SENHA"])

    situacao, _, _, onde = responsavel.enviar_formulario(
        "/cardapio/fotos/nova/", jpeg=jpeg, descricao="Prato Exemplo"
    )

    # O desvio (302) para a lista é o sinal de que salvou. Sem ele, fica no formulário.
    log = docker("logs", servidor.nome)
    assert (situacao, onde) == (200, "/cardapio/fotos/"), (log.stdout + log.stderr)[-2000:]
    ((resumo,),) = consultar(
        "SELECT resumo FROM cardapios_foto WHERE descricao = 'Prato Exemplo'"
    )
    endereco = f"/cardapio/fotos/arquivo/{resumo}.jpg"
    situacao, tipo, conteudo, _ = responsavel.pedir(endereco)
    assert (situacao, tipo) == (200, "image/jpeg")
    assert conteudo.startswith(b"\xff\xd8")
    assert Navegador(servidor.porta).pedir(endereco)[3].startswith("/entrar/")


def test_ca04_com_o_token_os_alunos_aparecem_e_o_almoco_chega(servidor, borda):
    responsavel = Navegador(servidor.porta)
    assert responsavel.entrar(DO_SERVIDOR["ADMIN_SENHA"])
    novo = responsavel.ler("/terminais/novo/")
    sede = re.search(r'<option value="(\d+)"[^>]*>Sede</option>', novo)[1]
    responsavel.enviar_formulario(
        "/terminais/novo/", nome="Terminal Exemplo", refeitorio=sede, ativo="on"
    )
    tela = re.search(r'href="(/terminais/\d+/)"', responsavel.ler("/terminais/"))[1]
    resposta = responsavel.enviar_formulario(tela, f"{tela}gerar-token/")
    token = re.search(r"<dd><code>([^<]+)</code>", resposta[2].decode())[1]

    com_token = Conteiner("terminal", "terminal-com-token").subir(
        DO_TERMINAL | {
            "TERMINAL_SERVIDOR_URL": f"https://{ENDERECO}",
            "TERMINAL_TOKEN": token,
            "SSL_CERT_FILE": "/borda.crt",  # só aqui: no Render o certificado é público
        },
        copiar=(borda, "/borda.crt"),
    )
    aluno = Navegador(com_token.porta, ("visita", SENHA_DO_TERMINAL))
    cursos = esperar(lambda: json.loads(aluno.ler("/api/turmas")), "turmas no terminal")
    matriculas = {
        pessoa["matricula"]
        for curso in cursos
        for turma in curso["turmas"]
        for pessoa in json.loads(aluno.ler(f"/api/turmas/{turma['id']}/alunos"))
    }
    assert matriculas == {m for (m,) in consultar("SELECT matricula FROM cadastros_aluno")}
    assert "FICT0101" in matriculas

    situacao, _, conteudo, _ = aluno.pedir(
        "/api/registros", b'{"matricula": "FICT0101", "vai_comer": true}',
        **{"Content-Type": "application/json"},
    )
    assert situacao == 200, conteudo
    chegou = esperar(
        lambda: consultar(
            "SELECT r.aluno_id, f.nome FROM refeicoes_registro r "
            "JOIN cadastros_refeitorio f ON f.id = r.refeitorio_id "
            "JOIN refeicoes_terminal t ON t.id = r.terminal_id "
            # O servidor de teste já nasce com almoços fictícios, de outros terminais.
            "WHERE r.vai_comer AND t.nome = 'Terminal Exemplo'"
        ),
        "almoço no servidor",
    )
    assert chegou == [("FICT0101", "Sede")]


def test_ca05_recriado_o_servidor_nao_repete_dados_nem_troca_a_senha(servidor):
    tabelas = (
        "cadastros_refeitorio", "cadastros_curso", "cadastros_turma", "cadastros_aluno",
        "contas_usuario",
    )
    contar = "SELECT " + ", ".join(f"(SELECT count(*) FROM {t})" for t in tabelas)
    antes = consultar(contar)
    assert "0" not in antes[0]

    # Outra senha no Render: vale a que já está no banco, que o responsável pode ter trocado.
    outra = "Outra $1 " + secrets.token_hex(8)
    servidor.subir(DO_SERVIDOR | {"ADMIN_SENHA": outra})

    assert consultar(contar) == antes
    assert Navegador(servidor.porta).entrar(DO_SERVIDOR["ADMIN_SENHA"])
    assert not Navegador(servidor.porta).entrar(outra)
