from datetime import datetime

import pytest

from recuperador import ntfs, scanner, ui


def test_tamanho_legivel():
    assert ui._tamanho_legivel(41) == "41 B"
    assert ui._tamanho_legivel(2048) == "2.0 KB"
    assert ui._tamanho_legivel(5 * 1024 * 1024) == "5.0 MB"


def test_letra_do_volume_ignora_o_espaco_livre():
    assert ui._letra_do_volume("C: (120 GB livres)") == "C:"
    assert ui._letra_do_volume("C:") == "C:"


def test_pastas_comuns_existentes(monkeypatch, tmp_path):
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setattr(ui.Path, "home", classmethod(lambda cls: tmp_path))

    assert ui._pastas_comuns_existentes() == ["Downloads"]


def test_e_item_de_sistema():
    assert ui._e_item_de_sistema("$Extend\\$Deleted\\0002000000034D0363DA1A19D")
    assert not ui._e_item_de_sistema("Downloads\\video.mp4")
    assert not ui._e_item_de_sistema("$RECYCLE.BIN\\arquivo.txt")


@pytest.fixture(scope="module")
def shared_app():
    # Um Tk root só para o módulo inteiro: criar/destruir um por teste é
    # instável no Tcl/Tk (às vezes falha sem motivo claro).
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
        root.withdraw()
    except tk.TclError as erro:
        pytest.skip(f"sem ambiente gráfico para testar a tela: {erro}")
    instancia = ui.App(root)
    yield instancia
    root.destroy()


@pytest.fixture
def app(shared_app):
    # Reseta o estado entre testes, já que a instância é compartilhada.
    shared_app.deleted = []
    shared_app.var_nome.set("")
    shared_app.var_extensao.set("")
    shared_app.var_ocultar_sistema.set(True)
    shared_app._coluna_ordenada = "caminho"
    shared_app._ordem_reversa = False
    shared_app._selecionados.clear()
    shared_app._scanning = False
    shared_app.var_pasta.set("")
    shared_app.tabela.delete(*shared_app.tabela.get_children())
    shared_app._linha_para_registro.clear()
    return shared_app


def _arquivo(nome, classificacao=scanner.PROVAVEL, path=None):
    return scanner.DeletedFile(
        record_number=hash(nome) % 1000,
        name=nome,
        path=path or f"Downloads\\{nome}",
        size=100,
        modified=datetime(2026, 1, 1),
        classification=classificacao,
    )


def test_filtro_por_nome(app):
    app.deleted = [_arquivo("video.mp4"), _arquivo("foto.png")]
    app.var_nome.set("video")

    linhas = app.tabela.get_children()
    assert len(linhas) == 1
    assert app.tabela.item(linhas[0], "values")[1] == "video.mp4"


def test_filtro_tambem_busca_na_pasta_quando_nome_e_so_um_hash(app):
    # Caso real: o nome é um hash ilegível, mas o termo buscado está na pasta.
    alvo = _arquivo("0002000000034D0363DA1A19D", path="Projetos\\Importante\\0002000000034D0363DA1A19D")
    outro = _arquivo("foto.png", path="Desktop\\foto.png")
    app.deleted = [alvo, outro]

    app.var_nome.set("importante")

    linhas = app.tabela.get_children()
    assert len(linhas) == 1
    assert app.tabela.item(linhas[0], "values")[1] == "0002000000034D0363DA1A19D"


def test_filtro_por_extensao(app):
    app.deleted = [_arquivo("video.mp4"), _arquivo("video.mov")]
    app.var_extensao.set("mov")

    linhas = app.tabela.get_children()
    assert len(linhas) == 1
    assert app.tabela.item(linhas[0], "values")[1] == "video.mov"


def test_oculta_itens_de_sistema_por_padrao(app):
    app.deleted = [
        _arquivo("video.mp4"),
        _arquivo("0002000...", path="$Extend\\$Deleted\\0002000..."),
    ]
    app._aplicar_filtros()

    linhas = app.tabela.get_children()
    assert len(linhas) == 1
    assert app.tabela.item(linhas[0], "values")[1] == "video.mp4"


def test_mostra_itens_de_sistema_quando_desmarcado(app):
    app.deleted = [
        _arquivo("video.mp4"),
        _arquivo("0002000...", path="$Extend\\$Deleted\\0002000..."),
    ]
    app.var_ocultar_sistema.set(False)
    app._aplicar_filtros()

    assert len(app.tabela.get_children()) == 2


def test_linha_para_registro_mapeia_corretamente(app):
    alvo = _arquivo("alvo.txt")
    app.deleted = [alvo]
    app._aplicar_filtros()

    (linha,) = app.tabela.get_children()
    assert app._linha_para_registro[linha] == alvo.record_number


def test_ordenar_por_tamanho(app):
    grande = scanner.DeletedFile(1, "grande.bin", "Downloads\\grande.bin", 500, None, scanner.PROVAVEL)
    pequeno = scanner.DeletedFile(2, "pequeno.bin", "Downloads\\pequeno.bin", 10, None, scanner.PROVAVEL)
    app.deleted = [grande, pequeno]

    app._ordenar_por("tamanho")
    nomes = [app.tabela.item(linha, "values")[1] for linha in app.tabela.get_children()]
    assert nomes == ["pequeno.bin", "grande.bin"]

    app._ordenar_por("tamanho")  # clicar de novo inverte
    nomes = [app.tabela.item(linha, "values")[1] for linha in app.tabela.get_children()]
    assert nomes == ["grande.bin", "pequeno.bin"]


def test_alternar_selecionar_tudo_marca_e_desmarca(app):
    a, b = _arquivo("a.txt"), _arquivo("b.txt")
    app.deleted = [a, b]
    app._aplicar_filtros()

    app._alternar_selecionar_tudo()
    assert app._selecionados == {a.record_number, b.record_number}
    valores = [app.tabela.item(linha, "values")[0] for linha in app.tabela.get_children()]
    assert valores == [ui.MARCADO, ui.MARCADO]

    app._alternar_selecionar_tudo()
    assert app._selecionados == set()


def test_selecao_persiste_atraves_de_filtros(app):
    video = _arquivo("video.mp4")
    foto = _arquivo("foto.png")
    app.deleted = [video, foto]
    app._aplicar_filtros()
    app._selecionados.add(video.record_number)
    app._aplicar_filtros()  # re-renderiza, como aconteceria ao digitar um filtro

    app.var_nome.set("video")
    (linha,) = app.tabela.get_children()
    assert app.tabela.item(linha, "values")[0] == ui.MARCADO


class _ThreadFalsa:
    """Substitui threading.Thread: não dispara nada, só guarda a chamada."""

    def __init__(self, target=None, args=(), daemon=None):
        self.target, self.args = target, args

    def start(self):
        pass


def test_aviso_de_pasta_explica_que_a_varredura_continua_sendo_do_disco_todo(
    app, monkeypatch
):
    monkeypatch.setattr(ui, "threading", type("T", (), {"Thread": _ThreadFalsa}))
    app.var_pasta.set("Downloads")

    app._iniciar_scan()

    assert "não guarda" in app.var_status.get()


def test_sem_pasta_nao_mostra_o_aviso(app, monkeypatch):
    monkeypatch.setattr(ui, "threading", type("T", (), {"Thread": _ThreadFalsa}))
    app.var_pasta.set("")

    app._iniciar_scan()

    assert "não guarda" not in app.var_status.get()


def test_scan_com_volume_nao_ntfs_nao_vira_falha_inesperada(app, monkeypatch):
    def levantar_erro(*args, **kwargs):
        raise ntfs.NtfsError("O volume não é NTFS.")

    monkeypatch.setattr(ui.cli, "open_scan_auto", levantar_erro)
    app._scan_em_segundo_plano("E:", None)

    tipo, mensagem = app._fila.get_nowait()
    assert tipo == "erro"
    assert mensagem == "O volume não é NTFS."


def test_scan_concluido_guarda_sistema_e_estado_genericos(app):
    deleted = [_arquivo("a.jpg")]
    app._scan_concluido(("fat32", "fonte-fake", ("boot-fake", "tabela-fake", None), deleted))

    assert app._filesystem == "fat32"
    assert app.source == "fonte-fake"
    assert app._estado == ("boot-fake", "tabela-fake", None)
    assert app.deleted == deleted


def test_recuperar_selecionados_usa_recover_found_auto(app, monkeypatch, tmp_path):
    deleted = [_arquivo("a.jpg")]
    app._scan_concluido(("fat32", "fonte-fake", ("boot-fake", "tabela-fake", None), deleted))
    app._selecionados.add(deleted[0].record_number)

    chamada = {}

    def fake_recover_found_auto(sistema, source, estado, deleted_, ids, destino):
        chamada.update(
            sistema=sistema, source=source, estado=estado, ids=ids, destino=destino
        )
        return []

    monkeypatch.setattr(ui.cli, "recover_found_auto", fake_recover_found_auto)
    monkeypatch.setattr(ui.filedialog, "askdirectory", lambda **kw: str(tmp_path))
    monkeypatch.setattr(ui.recovery, "check_destination", lambda *a: None)
    monkeypatch.setattr(ui.messagebox, "showinfo", lambda *a, **kw: None)

    app._recuperar_selecionados()

    assert chamada["sistema"] == "fat32"
    assert chamada["source"] == "fonte-fake"
    assert chamada["estado"] == ("boot-fake", "tabela-fake", None)
    assert chamada["ids"] == [deleted[0].record_number]


def test_barra_de_progresso_determinada(app):
    app._definir_progresso(0.5)

    assert str(app.progresso["mode"]) == "determinate"
    assert round(float(app.progresso["value"])) == 50


def test_barra_de_progresso_indeterminada_quando_sem_fracao(app):
    app._definir_progresso(None)

    assert str(app.progresso["mode"]) == "indeterminate"
    assert app._indeterminado is True


def test_barra_de_progresso_volta_a_determinada(app):
    app._definir_progresso(None)
    app._definir_progresso(0.2)

    assert str(app.progresso["mode"]) == "determinate"
    assert app._indeterminado is False


def test_escolher_pasta_comum_preenche_a_pasta(app, monkeypatch, tmp_path):
    (tmp_path / "Downloads").mkdir()
    monkeypatch.setattr(ui.Path, "home", classmethod(lambda cls: tmp_path))
    app.var_drive.set(f"{tmp_path.drive} (0 GB livres)")

    app.var_pasta_comum.set("Downloads")
    app._escolher_pasta_comum()

    assert app.var_pasta.get() == str(tmp_path).split(":", 1)[1].strip("\\") + "\\Downloads"
