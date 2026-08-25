#!/usr/bin/env python3
"""Mascote por agente: lê o estado do terminal e desenha um bichinho reagindo a ele.

Detecção sem depender de internals do Claude/Codex/agy: lê as últimas linhas visíveis
da VTE e classifica. Regra central: estado de trabalho (codificando/lendo/executando)
só vale enquanto a saída está mudando — se a tela ficou parada, o agente está ocioso
ou esperando confirmação, mesmo que o rodapé ainda mostre "Read 1 file".
"""
from __future__ import annotations

import math, re, sys, time, traceback
import gi
gi.require_version("Gdk", "3.0"); gi.require_version("Gtk", "3.0"); gi.require_version("Vte", "2.91")
from gi.repository import Gdk, GLib, Gtk, Vte
import skin_store

LARGURA, ALTURA = 86, 108          # canvas do mascote (inclui o rótulo de estado)
LINHAS_LIDAS = 18                  # quantas linhas do fim da tela são raspadas
INTERVALO_LEITURA = 0.75           # s entre raspagens do mesmo terminal; estado humano não exige polling agressivo
PARADO = 2.2                       # s sem saída nova = deixou de estar "trabalhando"
OCIOSO = 4.0                       # s sem saída nova = ocioso
DIGITANDO = 1.4                    # s desde a última tecla do usuário
DURACAO_MENSAGEM = 6.0             # s que o estado "mensagem" se mantém

# (rótulo, cor RGB, anima?) — paleta espelhando theme.css
ESTADOS = {
    "iniciando":   ("iniciando",   (0.00, 0.81, 0.93), True),
    "ocioso":      ("ocioso",      (0.35, 0.72, 0.62), True),
    "digitando":   ("você digita", (0.55, 0.85, 0.78), True),
    "pensando":    ("pensando",    (0.00, 0.81, 0.93), True),
    "codificando": ("codificando", (0.00, 0.96, 0.60), True),
    "lendo":       ("lendo",       (0.34, 0.87, 1.00), True),
    "executando":  ("executando",  (1.00, 0.72, 0.25), True),
    "confirmando": ("confirme!",   (1.00, 0.85, 0.20), True),
    "mensagem":    ("mensagem",    (0.86, 0.42, 1.00), True),
    "erro":        ("erro",        (1.00, 0.34, 0.42), True),
    "offline":     ("offline",     (0.35, 0.40, 0.42), False),
}

def _p(*alternativas):
    # MULTILINE porque o texto avaliado e a cauda visivel do terminal, varias linhas: os padroes
    # ancorados (^traceback, ^error, ^\s*\$ ) precisam valer por linha, nao so no inicio do bloco
    return re.compile("|".join(alternativas), re.IGNORECASE | re.MULTILINE)

# Ordem de prioridade importa: confirmação e erro vencem os estados de trabalho.
CONFIRMA = _p(r"do you trust", r"is this a project you created", r"você confia",
              r"enter to confirm", r"press enter to continue", r"esc to cancel",
              r"^\s*[>❯›]?\s*\d+\.\s*(yes|no|sim|n[ãa]o)", r"\(y/n\)", r"\[y/n\]",
              r"do you want to (proceed|allow)", r"permitir\?", r"requires permission",
              r"↑/↓\s*navigate", r"waiting for your (input|confirmation)")
# "failed" solto pintava o mascote de erro em resumo de teste ("1 failed, 12 passed").
# So conta como erro quando a frase e de falha mesmo, nao uma contagem.
ERRO = _p(r"^traceback ", r"\berror:", r"\bfatal:", r"command not found",
          r"permission denied", r"no such file or directory", r"\bexception\b",
          r"falha ao ", r"^error ", r"\bfailed to\b", r"\bfailed with\b",
          r"^\s*failed\b", r"\b(build|compil\w+|install|deploy|request|connection)\s+failed\b")
CODIFICA = _p(r"\b(edit|multiedit|write|update|create)\((?!.*read)", r"\bapplied patch\b",
              r"\bapply_patch\b", r"\bediting\b", r"\bwriting\b", r"\bescrevendo\b",
              r"\b(wrote|created|updated|edited|patched)\b", r"\+\d+\s+-\d+", r"\bdiff\b")
# "grep" solto casava em texto comum falando de grep; a chamada de ferramenta ja e pega por
# "grep(" e o uso real no shell aparece como "grep -..."
LE = _p(r"\b(read|grep|glob|search|list)\(", r"\bread \d+ file", r"\blisted \d+ director",
        r"\bsearching\b", r"\breading\b", r"\blendo\b", r"\bwebfetch\b", r"\bwebsearch\b",
        r"\bfetching\b", r"\bgrep\s+-")
# r"\$ " casava em "US$ 1.200" e em qualquer cifrao no meio da frase. Prompt de shell de
# verdade aparece no comeco da linha, sozinho ou depois de user@host:caminho.
EXECUTA = _p(r"\bbash\(", r"\bran \d+ shell", r"\bshell command\b", r"\brunning\b",
             r"\bexecutando\b", r"\bnpm |\bpytest\b|\bpython3? ", r"\bbuilding\b",
             r"^\s*\$ ", r"[\w.-]+@[\w.-]+:\S*\$ ")
PENSA = _p(r"\bcrunched\b", r"\bthinking\b", r"\bpensando\b", r"esc to interrupt",
           r"para interromper", r"\bworking\b", r"\belaborando\b", r"[✻✳✽·∗]\s*\w",
           r"\bcrunching\b", r"\bpondering\b")


class Mascote(Gtk.DrawingArea):
    """Desenha o bichinho. Só desenha: quem decide o estado é o Controlador."""

    def __init__(self, skin="classic"):
        super().__init__()
        self.set_size_request(LARGURA, ALTURA)
        self.set_can_focus(False)
        self.set_halign(Gtk.Align.END); self.set_valign(Gtk.Align.START)
        self.set_margin_top(6); self.set_margin_end(8)
        self.estado = "iniciando"; self.fase = 0.0; self.desde = time.monotonic()
        self.skin = skin_store.get(skin)["id"]; self.provocado = False
        self.detalhe = ""
        self.add_events(Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("enter-notify-event", self._hover, True)
        self.connect("leave-notify-event", self._hover, False)
        self.connect("draw", self.desenhar)

    def _hover(self, _widget, _event, entrou):
        self.provocado = entrou
        self.set_opacity(1.0 if self._spec()["personality"] in ("evil","toxic") else (0.16 if entrou else 1.0))
        self.queue_draw(); return False

    def definir_skin(self, skin):
        resolved=skin_store.get(skin)["id"]
        if resolved==self.skin:return
        self.skin = resolved
        self.set_tooltip_text(f"Skin {self._spec()['name']} · passe o mouse para interagir")
        self.queue_draw()

    def _spec(self):return skin_store.get(self.skin)

    @staticmethod
    def _rgb(value):
        value=value.lstrip("#"); return tuple(int(value[i:i+2],16)/255 for i in (0,2,4))

    def definir(self, estado, detalhe=""):
        if estado != self.estado: self.estado = estado; self.desde = time.monotonic()
        self.detalhe = detalhe
        dica = f"{ESTADOS[estado][0]}{(' · ' + detalhe) if detalhe else ''}"
        if dica != getattr(self, "_dica", None): self._dica = dica; self.set_tooltip_text(dica)

    # ---------- primitivas ----------
    def _caixa(self, cr, x, y, w, h, r):
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    def _brilho(self, cr, cor, alfa=0.30, largura=5.0):
        cr.set_source_rgba(*cor, alfa); cr.set_line_width(largura); cr.stroke_preserve()

    # ---------- desenho ----------
    def desenhar(self, _widget, cr):
        rotulo, cor, _anima = ESTADOS[self.estado]
        spec=self._spec(); personality=spec["personality"]
        if self.estado not in ("confirmando","mensagem","erro"):cor=self._rgb(spec["primary"])
        f = self.fase
        pulso = 0.5 + 0.5 * math.sin(f * (7.0 if self.estado in ("codificando", "confirmando") else 2.4))
        tremor = math.sin(f * 22) * (2.4 if self.provocado else 1.6) if self.estado == "erro" or (personality in ("evil","toxic") and self.provocado) else 0.0
        flutua = math.sin(f * 1.7) * 1.3 if self.estado != "offline" else 0.0

        # painel de fundo, para o mascote ficar legível sobre o texto do terminal
        self._caixa(cr, 1, 1, LARGURA - 2, ALTURA - 2, 12)
        cr.set_source_rgba(*self._rgb(spec["background"]),0.90); cr.fill_preserve()
        cr.set_source_rgba(*cor, 0.22 + 0.20 * pulso); cr.set_line_width(1.2); cr.stroke()

        cr.save(); cr.translate(tremor, flutua)
        if personality in ("evil","toxic"): self._chifres(cr, cor, f)
        self._antena(cr, cor, f, pulso)
        cr.set_line_width(1.6)
        self._caixa(cr, 15, 20, 56, 44, 11)
        cr.set_source_rgba(0.03, 0.07, 0.07, 0.92); cr.fill_preserve()
        self._brilho(cr, cor, 0.16 + 0.16 * pulso, 5.0)
        cr.set_source_rgba(*cor, 0.85); cr.set_line_width(1.5); cr.stroke()
        self._olhos(cr, cor, f)
        self._boca(cr, cor, f, pulso)
        cr.restore()

        self._acessorio(cr, cor, f, pulso)
        self._rotulo(cr, cor, rotulo)
        return False

    def _chifres(self, cr, cor, f):
        """Chifres, sobrancelhas e faíscas dão identidade própria à skin malvada."""
        cr.set_source_rgba(*cor, .92); cr.set_line_width(2.2)
        cr.move_to(24, 24); cr.curve_to(13, 16, 14, 7, 23, 12)
        cr.move_to(62, 24); cr.curve_to(73, 16, 72, 7, 63, 12); cr.stroke()
        cr.move_to(25, 31); cr.line_to(37, 35); cr.move_to(61, 31); cr.line_to(49, 35); cr.stroke()
        if self.provocado:
            for i in range(3):
                x=18+i*25; y=68+math.sin(f*9+i)*4
                cr.move_to(x,y); cr.line_to(x+3,y-7); cr.line_to(x+6,y); cr.close_path()
            cr.fill()

    def _antena(self, cr, cor, f, pulso):
        alto = 20 - (4 if self.estado == "offline" else 0)
        inclina = math.sin(f * 3.0) * 3 if self.estado in ("pensando", "lendo") else 0
        cr.set_line_width(1.4); cr.set_source_rgba(*cor, 0.7)
        cr.move_to(43, 20); cr.line_to(43 + inclina, alto - 12); cr.stroke()
        raio = 3.0 + (1.8 * pulso if self.estado != "offline" else 0)
        cr.arc(43 + inclina, alto - 13, raio, 0, 2 * math.pi)
        cr.set_source_rgba(*cor, 0.35 + 0.55 * pulso); cr.fill()

    def _olhos(self, cr, cor, f):
        cr.set_source_rgba(*cor, 0.95); e = self.estado
        for cx in (31, 55):
            if e == "offline":
                cr.set_line_width(2.2); cr.move_to(cx - 6, 38); cr.line_to(cx + 6, 38); cr.stroke()
            elif e == "erro":
                cr.set_line_width(2.2)
                cr.move_to(cx - 5, 33); cr.line_to(cx + 5, 43); cr.stroke()
                cr.move_to(cx + 5, 33); cr.line_to(cx - 5, 43); cr.stroke()
            elif e == "codificando":
                self._caixa(cr, cx - 6, 35.5, 12, 3.4, 1.6); cr.fill()
            elif e == "pensando":       # olhar para cima = pensativo
                cr.set_line_width(1.5); cr.arc(cx, 38, 5.4, 0, 2 * math.pi); cr.stroke()
                olhar = math.sin(f * 1.6) * 1.6
                cr.arc(cx + olhar, 35.6, 2.2, 0, 2 * math.pi); cr.fill()
            elif e == "lendo":
                cr.set_line_width(1.5); cr.arc(cx, 38, 5.6, 0, 2 * math.pi); cr.stroke()
                cr.arc(cx + math.sin(f * 3.4) * 3.0, 38, 2.3, 0, 2 * math.pi); cr.fill()
            elif e == "confirmando":
                cr.set_line_width(2.4); cr.move_to(cx, 31); cr.line_to(cx, 39); cr.stroke()
                cr.arc(cx, 43, 1.5, 0, 2 * math.pi); cr.fill()
            elif e == "mensagem":
                cr.set_line_width(2.2); cr.arc(cx, 40, 5.0, math.pi * 1.15, math.pi * 1.85); cr.stroke()
            elif e == "digitando":       # olha para baixo, para o que você escreve
                cr.arc(cx, 40.5, 3.4, 0, 2 * math.pi); cr.fill()
            elif e == "executando":
                self._caixa(cr, cx - 4, 34, 8, 8, 1.6); cr.fill()
            else:                        # ocioso / iniciando — pisca de vez em quando
                if (f % 4.0) < 0.15:
                    cr.set_line_width(2.0); cr.move_to(cx - 5, 38); cr.line_to(cx + 5, 38); cr.stroke()
                else:
                    cr.arc(cx, 38, 3.8, 0, 2 * math.pi); cr.fill()

    def _boca(self, cr, cor, f, pulso):
        e = self.estado; cr.set_source_rgba(*cor, 0.8); cr.set_line_width(1.8)
        personality=self._spec()["personality"]
        if personality in ("evil","toxic"):
            cr.move_to(33, 51); cr.line_to(53, 51); cr.line_to(49, 58); cr.line_to(45, 53); cr.line_to(41, 58); cr.line_to(37, 53); cr.close_path(); cr.stroke()
            return
        if personality == "ghost":
            cr.arc(43,54,8,math.pi*.1,math.pi*.9); cr.stroke(); return
        if e == "codificando":           # barrinhas correndo, como saída de código
            for i in range(4):
                largura = 4 + 3 * (0.5 + 0.5 * math.sin(f * 8 + i))
                cr.rectangle(30 + i * 6, 52, largura * 0.7, 2.4)
            cr.fill()
        elif e == "confirmando":
            cr.move_to(34, 54); cr.line_to(52, 54); cr.stroke()
        elif e in ("mensagem", "ocioso", "iniciando"):
            cr.arc(43, 50, 6.0, 0.25 * math.pi, 0.75 * math.pi); cr.stroke()
        elif e == "erro":
            cr.arc(43, 58, 6.0, 1.25 * math.pi, 1.75 * math.pi); cr.stroke()
        elif e == "offline":
            cr.set_dash([2.0, 2.0]); cr.move_to(34, 54); cr.line_to(52, 54); cr.stroke(); cr.set_dash([])
        else:
            cr.rectangle(35, 52, 16, 2.6); cr.set_source_rgba(*cor, 0.35 + 0.5 * pulso); cr.fill()

    def _acessorio(self, cr, cor, f, pulso):
        """Faixa abaixo da cabeça: é o que dá o "ele está fazendo X" à primeira vista."""
        e = self.estado; y = 74
        if e == "codificando":           # mãos digitando num teclado
            self._caixa(cr, 28, y + 6, 30, 7, 2.5)
            cr.set_source_rgba(*cor, 0.30); cr.fill_preserve()
            cr.set_source_rgba(*cor, 0.75); cr.set_line_width(1.0); cr.stroke()
            for i, deslocamento in enumerate((0, math.pi)):
                dy = abs(math.sin(f * 9 + deslocamento)) * 3.0
                self._caixa(cr, 32 + i * 16, y + 1 - dy, 9, 6, 2.5)
                cr.set_source_rgba(*cor, 0.95); cr.fill()
        elif e == "pensando":            # três pontos em cascata
            for i in range(3):
                a = 0.20 + 0.75 * (0.5 + 0.5 * math.sin(f * 4 - i * 1.1))
                cr.arc(31 + i * 12, y + 8, 3.0, 0, 2 * math.pi)
                cr.set_source_rgba(*cor, a); cr.fill()
        elif e == "lendo":               # folha com linhas deslizando
            self._caixa(cr, 30, y + 1, 26, 14, 2.5)
            cr.set_source_rgba(*cor, 0.18); cr.fill_preserve()
            cr.set_source_rgba(*cor, 0.75); cr.set_line_width(1.0); cr.stroke()
            cr.set_line_width(1.2)
            for i in range(3):
                deslize = (f * 14 + i * 5) % 15
                cr.set_source_rgba(*cor, 0.85 - i * 0.18)
                cr.move_to(33, y + 3 + deslize * 0.7); cr.line_to(33 + 18 - i * 4, y + 3 + deslize * 0.7); cr.stroke()
        elif e == "executando":          # engrenagem girando
            cr.save(); cr.translate(43, y + 8); cr.rotate(f * 2.2)
            cr.set_source_rgba(*cor, 0.85); cr.set_line_width(2.0)
            for i in range(6):
                a = i * math.pi / 3
                cr.move_to(math.cos(a) * 4, math.sin(a) * 4); cr.line_to(math.cos(a) * 8, math.sin(a) * 8)
            cr.stroke(); cr.arc(0, 0, 4.2, 0, 2 * math.pi); cr.stroke(); cr.restore()
        elif e == "confirmando":         # anel pulsando, pedindo atenção
            cr.set_line_width(2.0); cr.set_source_rgba(*cor, 0.25 + 0.65 * pulso)
            cr.arc(43, y + 8, 7 + 3 * pulso, 0, 2 * math.pi); cr.stroke()
            cr.select_font_face("monospace", 0, 1); cr.set_font_size(13)
            cr.set_source_rgba(*cor, 0.95); cr.move_to(39.5, y + 13); cr.show_text("!")
        elif e == "mensagem":            # envelope chegando
            balanco = math.sin(f * 5) * 2
            self._caixa(cr, 31 + balanco, y + 3, 24, 14, 2.0)
            cr.set_source_rgba(*cor, 0.25); cr.fill_preserve()
            cr.set_source_rgba(*cor, 0.9); cr.set_line_width(1.2); cr.stroke()
            cr.move_to(31 + balanco, y + 3); cr.line_to(43 + balanco, y + 11)
            cr.line_to(55 + balanco, y + 3); cr.stroke()
        elif e == "erro":
            cr.set_line_width(1.8); cr.set_source_rgba(*cor, 0.9)
            cr.move_to(43, y + 1); cr.line_to(51, y + 15); cr.line_to(35, y + 15); cr.close_path(); cr.stroke()
            cr.move_to(43, y + 6); cr.line_to(43, y + 11); cr.stroke()
            cr.arc(43, y + 13, 0.9, 0, 2 * math.pi); cr.fill()
        elif e == "digitando":           # cursor piscando
            cr.set_source_rgba(*cor, 0.9 if (f % 1.0) < 0.55 else 0.15)
            cr.rectangle(39, y + 4, 9, 11); cr.fill()
        elif e == "offline":
            cr.set_source_rgba(*cor, 0.55); cr.set_line_width(1.6); cr.set_dash([3.0, 3.0])
            cr.move_to(28, y + 9); cr.line_to(58, y + 9); cr.stroke(); cr.set_dash([])
        else:                            # ocioso — respiração lenta
            altura = 4 + 6 * (0.5 + 0.5 * math.sin(f * 1.9))
            cr.set_source_rgba(*cor, 0.6)
            for i in range(4):
                h = altura * (0.5 + 0.18 * i)
                cr.rectangle(31 + i * 7, y + 15 - h, 4.0, h)
            cr.fill()

    def _rotulo(self, cr, cor, rotulo):
        texto = rotulo
        if self.detalhe: texto = f"{rotulo} {self.detalhe}"
        cr.select_font_face("monospace", 0, 1); cr.set_font_size(9.0)
        largura = cr.text_extents(texto)[4]
        if largura > LARGURA - 8:
            cr.set_font_size(7.6); largura = cr.text_extents(texto)[4]
        cr.set_source_rgba(*cor, 0.95)
        cr.move_to((LARGURA - largura) / 2, ALTURA - 5); cr.show_text(texto)


class Controlador:
    """Liga um Mascote a um Vte.Terminal e mantém o estado atualizado."""

    _falha_de_leitura_avisada = False   # o aviso de _cauda() sai uma vez, não a cada 12 fps

    def __init__(self, terminal: Vte.Terminal, skin="classic"):
        self.terminal = terminal; self.widget = Mascote(skin)
        agora = time.monotonic()
        self.mudou_em = agora; self.digitou_em = 0.0; self.mensagem_em = 0.0
        self.leu_em = 0.0; self.sujo = True; self.saiu = False
        self.estado = "iniciando"; self.mudou_estado_em = agora
        terminal.connect("contents-changed", self._mudou)
        terminal.connect("commit", self._digitou)
        terminal.connect("bell", lambda *_a: setattr(self, "mensagem_em", time.monotonic()))

    # ---------- sinais ----------
    def _mudou(self, *_a):
        self.mudou_em = time.monotonic(); self.sujo = True

    def _digitou(self, _terminal, texto, _tamanho):
        if texto and texto not in ("\r", "\n"): self.digitou_em = time.monotonic()

    def marcar_mensagem(self):
        self.mensagem_em = time.monotonic()

    def marcar_saida(self):
        self.saiu = True; self.widget.definir("offline"); self.widget.queue_draw()

    # ---------- leitura da tela ----------
    def _cauda(self):
        """Últimas linhas visíveis. get_text_range foi depreciado na VTE 0.76 e devolve None."""
        try:
            colunas = self.terminal.get_column_count()
            _coluna, linha = self.terminal.get_cursor_position()
            inicio = max(0, linha - LINHAS_LIDAS)
            bruto = self.terminal.get_text_range_format(Vte.Format.TEXT, inicio, 0, linha, max(0, colunas - 1))
            texto = bruto[0] if isinstance(bruto, tuple) else bruto
            return texto or ""
        except Exception as error:
            # antes era um "except Exception: return \"\"" mudo: se get_text_range_format sumisse
            # ou trocasse de assinatura na VTE instalada, TODOS os mascotes ficavam em
            # pensando/ocioso para sempre e nada indicava a falha
            if not Controlador._falha_de_leitura_avisada:
                Controlador._falha_de_leitura_avisada = True
                print(f"mascote: nao consegui ler a tela do terminal ({type(error).__name__}: {error}). "
                      "Os mascotes vao ficar sem estado real.", file=sys.stderr)
                traceback.print_exc()
            return ""

    def _classificar(self, agora):
        if self.saiu: return "offline", ""
        if agora - self.mensagem_em < DURACAO_MENSAGEM: return "mensagem", ""
        paralisado = agora - self.mudou_em
        if self.sujo and agora - self.leu_em >= INTERVALO_LEITURA:
            self.leu_em = agora; self.sujo = False; self.cauda = self._cauda()
        linhas = [l for l in getattr(self, "cauda", "").splitlines() if l.strip()]
        recentes = linhas[-6:]
        if any(CONFIRMA.search(l) for l in recentes): return "confirmando", ""
        if paralisado > PARADO:                       # tela parada: rodapé antigo não conta como trabalho
            if agora - self.digitou_em < DIGITANDO: return "digitando", ""
            if any(ERRO.search(l) for l in recentes): return "erro", ""
            return "ocioso", f"{int(paralisado)}s" if paralisado < 600 else ""
        for linha in reversed(recentes):              # a linha mais recente manda
            if ERRO.search(linha): return "erro", ""
            if CODIFICA.search(linha): return "codificando", ""
            if EXECUTA.search(linha): return "executando", ""
            if LE.search(linha): return "lendo", ""
            if PENSA.search(linha): return "pensando", ""
        if agora - self.digitou_em < DIGITANDO: return "digitando", ""
        return "pensando", ""

    def tick(self, agora, fase, redraw=True):
        estado, detalhe = self._classificar(agora)
        if estado != self.estado: self.estado = estado; self.mudou_estado_em = agora
        if estado in ("codificando", "lendo", "executando", "pensando"):
            decorrido = int(agora - self.mudou_estado_em)
            detalhe = f"{decorrido}s" if decorrido else ""
        anterior = self.widget.estado
        self.widget.fase = fase; self.widget.definir(estado, detalhe)
        if redraw and (ESTADOS[estado][2] or estado != anterior): self.widget.queue_draw()


def envolver(terminal: Vte.Terminal, skin="classic"):
    """Devolve (overlay pronto para entrar no Frame, controlador do mascote)."""
    controlador = Controlador(terminal, skin)
    overlay = Gtk.Overlay(); overlay.add(terminal); overlay.add_overlay(controlador.widget)
    overlay.set_overlay_pass_through(controlador.widget, True)
    # O pass_through acima nao basta: medido com XTEST, o clique no canto 86x108 do bichinho
    # continua parando nele e o quadrante nao ganha o foco. Tirar a janela do Mascote resolveria
    # o clique mas mataria o enter/leave que o desbota no hover; entao o clique e repassado na mao.
    controlador.widget.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    controlador.widget.connect("button-press-event", lambda _w, _e: terminal.grab_focus() or False)
    return overlay, controlador


DURACAO_VOO = 1.35                  # s que uma carta leva para cruzar a grade
ALTITUDE_VOO = 60                   # px que ela sobe no meio do caminho
COR_CARTA = (0.86, 0.42, 1.00)      # mesmo roxo do estado "mensagem"


class CamadaVoo(Gtk.DrawingArea):
    """Sobrepõe a grade inteira: desenha as cartas voando de um mascote a outro
    quando send/report entrega uma mensagem. Pequena ao decolar, grande no auge
    do voo ("alto"), pequena de novo ao pousar no mascote de destino."""

    def __init__(self):
        super().__init__()
        # Sem GdkWindow propria a camada nao recebe clique nenhum — e por isso o clique chega ao
        # quadrante embaixo dela. Testado com XTEST nesta maquina (GTK 3.24.41): com janela
        # propria + set_overlay_pass_through(True), a camada cobre a grade inteira e engole TODO
        # clique (o foco nunca sai do quadrante inicial); sem janela, o clique foca o quadrante
        # certo e a carta continua sendo desenhada por cima do VTE.
        self.set_has_window(False)
        self.set_halign(Gtk.Align.FILL); self.set_valign(Gtk.Align.FILL)
        self.voos = []; self._temporizador = None
        self.connect("draw", self._desenhar)

    def voar(self, origem, destino, cor=COR_CARTA, ao_chegar=None, objeto="carta"):
        self.voos.append({"origem": origem, "destino": destino, "t0": time.monotonic(),
                           "cor": cor, "ao_chegar": ao_chegar, "disparado": False,"objeto":objeto})
        if self._temporizador is None:
            self._temporizador = GLib.timeout_add(int(1000 / 30), self._passo)

    def _passo(self):
        agora = time.monotonic(); vivos = []
        for voo in self.voos:
            if agora - voo["t0"] >= DURACAO_VOO:
                if voo["ao_chegar"] and not voo["disparado"]:
                    voo["disparado"] = True
                    try: voo["ao_chegar"]()
                    except Exception: pass
                continue
            vivos.append(voo)
        self.voos = vivos
        self.queue_draw()
        if not self.voos:
            self._temporizador = None; return False
        return True

    def _desenhar(self, _widget, cr):
        agora = time.monotonic()
        for voo in self.voos:
            p = min(1.0, max(0.0, (agora - voo["t0"]) / DURACAO_VOO))
            (x0, y0), (x1, y1) = voo["origem"], voo["destino"]
            x = x0 + (x1 - x0) * p
            y = y0 + (y1 - y0) * p - math.sin(p * math.pi) * ALTITUDE_VOO
            escala = max(0.30, 0.45 + 0.95 * math.sin(p * math.pi))  # pequena -> grande -> pequena
            if voo.get("objeto")=="carta":self._carta(cr,x,y,escala,voo["cor"])
            else:self._objeto(cr,x,y,escala,voo.get("objeto","pedra"),p)
        return False

    def _carta(self, cr, x, y, escala, cor):
        cr.save(); cr.translate(x, y); cr.scale(escala, escala)
        cr.set_line_width(1.8)
        cr.rectangle(-13, -9, 26, 18)
        cr.set_source_rgba(0.03, 0.07, 0.07, 0.94); cr.fill_preserve()
        cr.set_source_rgba(*cor, 0.95); cr.stroke()
        cr.move_to(-13, -9); cr.line_to(0, 4); cr.line_to(13, -9); cr.stroke()
        cr.restore()

    def _objeto(self,cr,x,y,escala,tipo,p):
        """Projéteis cartunescos usados quando um agente opera o navegador."""
        cr.save(); cr.translate(x,y); cr.rotate(p*math.pi*5); cr.scale(escala,escala)
        if tipo=="tomate":
            cr.arc(0,0,10,0,math.tau); cr.set_source_rgb(1,.18,.20); cr.fill()
            cr.set_source_rgb(.10,.85,.38); cr.move_to(-5,-7); cr.line_to(0,-13); cr.line_to(5,-7); cr.fill()
        elif tipo=="pato":
            cr.set_source_rgb(1,.82,.12); cr.arc(0,1,9,0,math.tau); cr.fill(); cr.arc(7,-6,6,0,math.tau); cr.fill()
            cr.set_source_rgb(1,.42,.05); cr.rectangle(11,-7,7,4); cr.fill()
        else:
            cr.set_source_rgb(.52,.59,.58); cr.move_to(-10,5); cr.line_to(-6,-8); cr.line_to(5,-11); cr.line_to(11,1); cr.line_to(5,9); cr.close_path(); cr.fill()
        cr.restore()


class Animador:
    """Timer adaptativo: 4 fps no painel visível e 1 leitura/s quando oculto."""

    def __init__(self, janela, controladores, fps=4):
        self.janela = janela; self.controladores = controladores; self.ativo = True
        self.inicio = time.monotonic(); self.visivel = True; self.ultima_leitura_oculta=0.0
        GLib.timeout_add(int(1000 / fps), self._passo)

    def _passo(self):
        if not self.ativo: return False
        agora = time.monotonic(); painel_visivel=self.janela.get_mapped(); desenhar=painel_visivel and self.visivel
        # Sessões escondidas ainda atualizam o estado para o widget flutuante, mas só 1x/s
        # e sem invalidar áreas Cairo que não estão na tela.
        if not painel_visivel and agora-self.ultima_leitura_oculta<1.0:return True
        if not desenhar and painel_visivel and agora-self.ultima_leitura_oculta<1.0:return True
        if not desenhar:self.ultima_leitura_oculta=agora
        fase = agora - self.inicio
        for controlador in list(self.controladores):
            try: controlador.tick(agora, fase, redraw=desenhar)
            except Exception: pass          # um mascote com problema nunca derruba o painel
        return True

    def parar(self):
        self.ativo = False
