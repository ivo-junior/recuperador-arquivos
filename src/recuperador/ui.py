"""Tela em Tkinter: lista e recupera arquivos apagados em NTFS."""

import queue
import shutil
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import cli, fat, ntfs, recovery, scanner, volume

COLUNA_SELECAO = "sel"
COLUNAS = (COLUNA_SELECAO, "nome", "classificacao", "tamanho", "modificado", "caminho")
COLUNAS_ORDENAVEIS = ("nome", "classificacao", "tamanho", "modificado", "caminho")
TITULOS = {
    COLUNA_SELECAO: "",
    "nome": "Nome",
    "classificacao": "Classificação",
    "tamanho": "Tamanho",
    "modificado": "Modificado",
    "caminho": "Caminho original",
}
COR_POR_CLASSIFICACAO = {
    scanner.PROVAVEL: "#1a7f37",
    scanner.PARCIAL: "#9a6700",
    scanner.PERDIDO: "#b91c1c",
    scanner.NAO_SUPORTADO: "#6b7280",
}
# Pastas comuns do usuário, oferecidas como atalho quando existirem.
PASTAS_COMUNS = ["Desktop", "Downloads", "Documents", "Pictures", "Videos", "Music"]
# Pastas internas do NTFS (não são arquivos do usuário) — ocultas por padrão.
PASTAS_DE_SISTEMA = {"$extend"}
MARCADO, DESMARCADO = "☑", "☐"

CHAVES_DE_ORDENACAO = {
    "nome": lambda item: item.name.lower(),
    "classificacao": lambda item: item.classification,
    "tamanho": lambda item: item.size,
    "modificado": lambda item: item.modified or datetime.min,
    "caminho": lambda item: item.path.lower(),
}


def _tamanho_legivel(bytes_: int) -> str:
    valor = float(bytes_)
    for unidade in ("B", "KB", "MB", "GB", "TB"):
        if valor < 1024 or unidade == "TB":
            return f"{valor:.0f} {unidade}" if unidade == "B" else f"{valor:.1f} {unidade}"
        valor /= 1024
    return f"{valor:.1f} TB"


def _opcoes_de_volume() -> list[str]:
    """Letras de unidade disponíveis agora, com espaço livre quando possível."""
    opcoes = []
    for letra in volume.listar_volumes():
        try:
            livre = shutil.disk_usage(f"{letra}\\").free / (1024**3)
            opcoes.append(f"{letra} ({livre:.0f} GB livres)")
        except OSError:
            opcoes.append(letra)
    return opcoes


def _letra_do_volume(texto: str) -> str:
    """Extrai 'C:' de algo como 'C: (120 GB livres)'."""
    return texto.split()[0] if texto else texto


def _pastas_comuns_existentes() -> list[str]:
    home = Path.home()
    return [nome for nome in PASTAS_COMUNS if (home / nome).is_dir()]


def _e_item_de_sistema(path: str) -> bool:
    """Pastas internas do NTFS (ex.: `$Extend\\$Deleted`), não arquivos do usuário."""
    primeiro_segmento = path.split("\\", 1)[0].lower()
    return primeiro_segmento in PASTAS_DE_SISTEMA


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Recuperador de Arquivos")
        self.root.geometry("1024x640")
        self.root.protocol("WM_DELETE_WINDOW", self._fechar)

        self._fila: queue.Queue = queue.Queue()
        self._scanning = False
        self._indeterminado = False
        self.source = None
        self._filesystem = None
        self._estado = None
        self.deleted: list[scanner.DeletedFile] = []
        self._linha_para_registro: dict[str, int] = {}
        self._selecionados: set[int] = set()
        self._coluna_ordenada = "caminho"
        self._ordem_reversa = False

        self._montar_widgets()
        self.root.after(100, self._processar_fila)

    # --- montagem da tela ---------------------------------------------------

    def _montar_widgets(self) -> None:
        topo = ttk.Frame(self.root, padding=8)
        topo.pack(fill="x")

        ttk.Label(topo, text="Volume:").grid(row=0, column=0, sticky="w")
        self.var_drive = tk.StringVar(value="C:")
        self.combo_volume = ttk.Combobox(
            topo, textvariable=self.var_drive, width=18, state="readonly",
            values=_opcoes_de_volume(),
        )
        self.combo_volume.grid(row=0, column=1, padx=(4, 16))
        self.combo_volume.bind("<Button-1>", lambda _e: self._atualizar_lista_de_volumes())
        self.combo_volume.bind("<<ComboboxSelected>>", lambda _e: self.var_pasta_comum.set(""))

        ttk.Label(topo, text="Pasta (opcional):").grid(row=0, column=2, sticky="w")
        self.var_pasta = tk.StringVar()
        ttk.Entry(topo, textvariable=self.var_pasta, width=32).grid(row=0, column=3, padx=4)

        self.var_pasta_comum = tk.StringVar()
        self.combo_pastas = ttk.Combobox(
            topo, textvariable=self.var_pasta_comum, width=12, state="readonly",
            values=_pastas_comuns_existentes(),
        )
        self.combo_pastas.grid(row=0, column=4, padx=(0, 4))
        self.combo_pastas.bind("<<ComboboxSelected>>", self._escolher_pasta_comum)

        ttk.Button(topo, text="Procurar pasta...", command=self._escolher_pasta_filtro).grid(
            row=0, column=5, padx=(0, 16)
        )

        self.botao_procurar = ttk.Button(topo, text="Procurar apagados", command=self._iniciar_scan)
        self.botao_procurar.grid(row=0, column=6)

        filtros = ttk.Frame(self.root, padding=(8, 0, 8, 8))
        filtros.pack(fill="x")
        ttk.Label(filtros, text="Nome ou pasta contém:").grid(row=0, column=0, sticky="w")
        self.var_nome = tk.StringVar()
        self.var_nome.trace_add("write", lambda *_: self._aplicar_filtros())
        ttk.Entry(filtros, textvariable=self.var_nome, width=24).grid(row=0, column=1, padx=(4, 16))

        ttk.Label(filtros, text="Extensão:").grid(row=0, column=2, sticky="w")
        self.var_extensao = tk.StringVar()
        self.var_extensao.trace_add("write", lambda *_: self._aplicar_filtros())
        ttk.Entry(filtros, textvariable=self.var_extensao, width=10).grid(row=0, column=3, padx=4)

        self.var_ocultar_sistema = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            filtros,
            text="Ocultar itens de sistema ($Extend)",
            variable=self.var_ocultar_sistema,
            command=self._aplicar_filtros,
        ).grid(row=0, column=4, padx=(16, 0))

        tabela_frame = ttk.Frame(self.root, padding=(8, 0))
        tabela_frame.pack(fill="both", expand=True)
        self.tabela = ttk.Treeview(
            tabela_frame, columns=COLUNAS, show="headings", selectmode="none"
        )
        self.tabela.heading(COLUNA_SELECAO, text=DESMARCADO, command=self._alternar_selecionar_tudo)
        self.tabela.column(COLUNA_SELECAO, width=28, anchor="center", stretch=False)
        for coluna in COLUNAS_ORDENAVEIS:
            self.tabela.heading(
                coluna, text=TITULOS[coluna], command=lambda c=coluna: self._ordenar_por(c)
            )
        self.tabela.column("nome", width=190)
        self.tabela.column("classificacao", width=100, anchor="center")
        self.tabela.column("tamanho", width=90, anchor="e")
        self.tabela.column("modificado", width=130, anchor="center")
        self.tabela.column("caminho", width=360)
        for classificacao, cor in COR_POR_CLASSIFICACAO.items():
            self.tabela.tag_configure(classificacao, foreground=cor)
        self.tabela.bind("<Button-1>", self._clique_na_tabela)

        barra = ttk.Scrollbar(tabela_frame, orient="vertical", command=self.tabela.yview)
        self.tabela.configure(yscrollcommand=barra.set)
        self.tabela.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")

        rodape = ttk.Frame(self.root, padding=8)
        rodape.pack(fill="x")
        self.botao_recuperar = ttk.Button(
            rodape, text="Recuperar selecionados...", command=self._recuperar_selecionados,
            state="disabled",
        )
        self.botao_recuperar.pack(side="left")
        self.var_contagem_selecao = tk.StringVar(value="")
        ttk.Label(rodape, textvariable=self.var_contagem_selecao).pack(side="left", padx=12)

        self.progresso = ttk.Progressbar(self.root, orient="horizontal", mode="determinate")
        self.progresso.pack(fill="x", padx=8)

        self.var_status = tk.StringVar(value="Pronto. Escolha um volume e clique em Procurar.")
        ttk.Label(self.root, textvariable=self.var_status, padding=8, anchor="w").pack(fill="x")

    # --- ações ---------------------------------------------------------------

    def _atualizar_lista_de_volumes(self) -> None:
        self.combo_volume["values"] = _opcoes_de_volume()

    def _escolher_pasta_comum(self, _evento=None) -> None:
        nome = self.var_pasta_comum.get()
        if nome:
            self._definir_pasta_a_partir_de(Path.home() / nome)

    def _definir_pasta_a_partir_de(self, caminho: Path) -> None:
        drive = _letra_do_volume(self.var_drive.get()).rstrip("\\").rstrip(":")
        if caminho.drive.rstrip(":").upper() == drive.upper():
            self.var_pasta.set(str(caminho).split(":", 1)[1].strip("\\"))
        else:
            messagebox.showwarning(
                "Pasta de outro volume",
                f"'{caminho}' está em {caminho.drive}, não em {self.var_drive.get()}. "
                "Digite o caminho manualmente se for mesmo essa a intenção.",
            )

    def _escolher_pasta_filtro(self) -> None:
        escolhida = filedialog.askdirectory()
        if escolhida:
            self._definir_pasta_a_partir_de(Path(escolhida))

    def _iniciar_scan(self) -> None:
        if self._scanning:
            return
        drive = _letra_do_volume(self.var_drive.get())
        pasta = self.var_pasta.get().strip() or None
        if not drive:
            messagebox.showerror("Volume vazio", "Informe um volume, ex.: C:")
            return

        self._fechar_fonte_atual()
        self.deleted = []
        self._selecionados.clear()
        self.tabela.delete(*self.tabela.get_children())
        self.botao_recuperar.configure(state="disabled")
        self._scanning = True
        self.botao_procurar.configure(state="disabled", text="Procurando...")
        aviso_pasta = (
            " A pasta só filtra o que aparece na lista: o NTFS não guarda "
            "onde cada apagado estava sem ler a MFT inteira primeiro."
            if pasta
            else ""
        )
        self.var_status.set(
            "Procurando... isso pode levar mais de um minuto em discos grandes."
            + aviso_pasta
        )
        self._definir_progresso(0.0)

        threading.Thread(target=self._scan_em_segundo_plano, args=(drive, pasta), daemon=True).start()

    def _scan_em_segundo_plano(self, drive: str, pasta: str | None) -> None:
        def avisar(texto: str) -> None:
            self._fila.put(("log", texto))

        def progresso(fracao: float | None) -> None:
            self._fila.put(("progresso", fracao))

        try:
            resultado = cli.open_scan_auto(drive, folder=pasta, on_message=avisar, on_progress=progresso)
            self._fila.put(("ok", resultado))
        except (
            volume.VolumeError,
            scanner.ScanError,
            ntfs.NtfsError,
            fat.FatError,
            fat.UnsupportedFilesystemError,
        ) as erro:
            # Esperado: disco sem permissão, formato não suportado ou estrutura ilegível.
            self._fila.put(("erro", str(erro)))
        except Exception as erro:  # noqa: BLE001 - mostra qualquer falha realmente inesperada
            self._fila.put(("erro", f"Falha inesperada: {erro}"))

    def _processar_fila(self) -> None:
        try:
            while True:
                tipo, dado = self._fila.get_nowait()
                if tipo == "log":
                    self.var_status.set(dado)
                elif tipo == "progresso":
                    self._definir_progresso(dado)
                elif tipo == "ok":
                    self._scan_concluido(dado)
                elif tipo == "erro":
                    self._scan_falhou(dado)
        except queue.Empty:
            pass
        self.root.after(100, self._processar_fila)

    def _definir_progresso(self, fracao: float | None) -> None:
        if fracao is None:
            if not self._indeterminado:
                self.progresso.configure(mode="indeterminate")
                self.progresso.start(12)
                self._indeterminado = True
            return
        if self._indeterminado:
            self.progresso.stop()
            self.progresso.configure(mode="determinate")
            self._indeterminado = False
        self.progresso["value"] = max(0.0, min(fracao, 1.0)) * 100

    def _scan_concluido(self, resultado) -> None:
        self._filesystem, self.source, self._estado, self.deleted = resultado
        self._scanning = False
        self.botao_procurar.configure(state="normal", text="Procurar apagados")
        self.botao_recuperar.configure(state="normal" if self.deleted else "disabled")
        self.var_status.set(f"{len(self.deleted)} arquivo(s) apagado(s) encontrado(s).")
        self._aplicar_filtros()

    def _scan_falhou(self, mensagem: str) -> None:
        self._scanning = False
        self.botao_procurar.configure(state="normal", text="Procurar apagados")
        self._definir_progresso(0.0)
        self.var_status.set("Falhou.")
        messagebox.showerror("Não foi possível procurar", mensagem)

    # --- tabela: filtro, ordenação e seleção ----------------------------------

    def _ordenar_por(self, coluna: str) -> None:
        if self._coluna_ordenada == coluna:
            self._ordem_reversa = not self._ordem_reversa
        else:
            self._coluna_ordenada = coluna
            self._ordem_reversa = False
        self._aplicar_filtros()

    def _aplicar_filtros(self) -> None:
        self.tabela.delete(*self.tabela.get_children())
        self._linha_para_registro.clear()
        # Busca no caminho inteiro, não só no nome: o nome às vezes é um hash
        # (ex.: itens de $Extend\$Deleted) e o termo buscado pode estar só
        # numa pasta do caminho original, não no arquivo em si.
        busca_filtro = self.var_nome.get().strip().lower()
        extensao_filtro = self.var_extensao.get().strip().lower().lstrip(".")
        ocultar_sistema = self.var_ocultar_sistema.get()

        chave = CHAVES_DE_ORDENACAO.get(self._coluna_ordenada, CHAVES_DE_ORDENACAO["caminho"])
        itens = sorted(self.deleted, key=chave, reverse=self._ordem_reversa)

        for item in itens:
            if busca_filtro and busca_filtro not in item.path.lower():
                continue
            if extensao_filtro and not item.name.lower().endswith(f".{extensao_filtro}"):
                continue
            if ocultar_sistema and _e_item_de_sistema(item.path):
                continue
            modificado = item.modified.strftime("%Y-%m-%d %H:%M") if item.modified else "-"
            marcado = MARCADO if item.record_number in self._selecionados else DESMARCADO
            linha = self.tabela.insert(
                "",
                "end",
                values=(
                    marcado,
                    item.name,
                    item.classification,
                    _tamanho_legivel(item.size),
                    modificado,
                    item.path,
                ),
                tags=(item.classification,),
            )
            self._linha_para_registro[linha] = item.record_number

        self._atualizar_contagem_selecao()

    def _clique_na_tabela(self, evento) -> None:
        if self.tabela.identify_region(evento.x, evento.y) != "cell":
            return
        if self.tabela.identify_column(evento.x) != f"#{COLUNAS.index(COLUNA_SELECAO) + 1}":
            return
        linha = self.tabela.identify_row(evento.y)
        registro = self._linha_para_registro.get(linha)
        if registro is None:
            return
        self._selecionados.symmetric_difference_update({registro})
        self._atualizar_checkbox_da_linha(linha, registro)
        self._atualizar_contagem_selecao()

    def _atualizar_checkbox_da_linha(self, linha: str, registro: int) -> None:
        valores = list(self.tabela.item(linha, "values"))
        valores[0] = MARCADO if registro in self._selecionados else DESMARCADO
        self.tabela.item(linha, values=valores)

    def _alternar_selecionar_tudo(self) -> None:
        visiveis = [self._linha_para_registro[linha] for linha in self.tabela.get_children()]
        if visiveis and all(r in self._selecionados for r in visiveis):
            self._selecionados.difference_update(visiveis)
        else:
            self._selecionados.update(visiveis)
        self._aplicar_filtros()

    def _atualizar_contagem_selecao(self) -> None:
        total = len(self._selecionados)
        self.var_contagem_selecao.set(f"{total} selecionado(s)" if total else "")

    # --- recuperação -----------------------------------------------------------

    def _recuperar_selecionados(self) -> None:
        if not self._selecionados:
            messagebox.showinfo("Nada selecionado", "Marque ao menos um arquivo na lista.")
            return
        destino = filedialog.askdirectory(title="Pasta destino (em outro volume)")
        if not destino:
            return

        drive = _letra_do_volume(self.var_drive.get())
        try:
            recovery.check_destination(drive, destino)
        except recovery.RecoveryError as erro:
            messagebox.showerror("Destino inválido", str(erro))
            return

        resultados = cli.recover_found_auto(
            self._filesystem, self.source, self._estado,
            self.deleted, list(self._selecionados), destino,
        )
        linhas = [
            f"{'OK' if r.ok else 'FALHOU'} — registro {r.record_number}: {r.message}"
            for r in resultados
        ]
        sucesso = sum(1 for r in resultados if r.ok)
        messagebox.showinfo(
            "Recuperação concluída",
            f"{sucesso} de {len(resultados)} recuperado(s) para {destino}.\n\n" + "\n".join(linhas),
        )

    def _fechar_fonte_atual(self) -> None:
        if self.source is not None:
            self.source.close()
            self.source = None

    def _fechar(self) -> None:
        self._fechar_fonte_atual()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
