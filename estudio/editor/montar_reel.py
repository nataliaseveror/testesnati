#!/usr/bin/env python3
"""Monta um Reel a partir de um roteiro em JSON: trechos do bruto, velocidade,
textos na tela (com palavra destacada) e cartela final com logo.

Uso:
  python3 montar_reel.py roteiro.json --saida reel.mp4

Roteiro (exemplo em reels/cadeira-salvasofa.json):
{
  "bruto": "bruto.mp4",
  "velocidade": 1.3,
  "trechos": [[0, 15.5]],
  "zoom": 1.06,
  "textos": [ {"de": 0, "ate": 2.5, "texto": "ESSA CADEIRA *PARECIA* LIMPA..."} ],
  "estilo": "estilos/estofados.json",
  "final": {"logo": "../marcas/salvasofa/logo.jpg", "fundo": "#073c4e", "duracao": 3,
            "linhas": ["Atendemos POA e Vale dos Sinos"], "chamada": "Chama no direct para orçamento"}
}
Palavras entre *asteriscos* saem na cor de destaque. Tempos dos textos são do vídeo já acelerado.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path

AQUI = Path(__file__).parent


def rodar(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr[-2500:])
    return r


def cor_ass(h):
    h = h.lstrip("#")
    return f"&H00{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def t_ass(t):
    return f"{int(t//3600)}:{int(t%3600//60):02d}:{t%60:05.2f}"


def ass_textos(textos, L, W, H):
    tam = round(H * L.get("tamanho_texto", 0.052))
    cont = max(2, round(H * L.get("espessura_contorno", 0.007)))
    dest = cor_ass(L["cor_destaque"])
    cab = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: T,{L['fonte']},{tam},{cor_ass(L['cor'])},{dest},{cor_ass(L['contorno'])},&H64000000,-1,0,0,0,100,100,0,0,1,{cont},2,8,{round(W*.07)},{round(W*.07)},{round(H*.13)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    linhas = []
    y = round(H * .13)
    for t in textos:
        dur = round((t["ate"] - t["de"]) * 1000)
        # animação: o bloco sobe e cresce, cada palavra "quica" ao entrar,
        # a palavra destacada pulsa e o bloco some em fade no fim
        cab_linha = (f"{{\\an8\\move({W//2},{y+70},{W//2},{y},0,240)\\fad(0,170)"
                     f"}}")
        out, i = [], 0
        for n, parte in enumerate(t["texto"].split("*")):
            destaque = n % 2 == 1
            for linha_idx, linha in enumerate(parte.split("\n")):
                if linha_idx:
                    out.append("\\N")
                for w in re.findall(r"\S+|\s+", linha):
                    if w.isspace():
                        out.append(w); continue
                    t0 = 90 * i; i += 1
                    tags = (f"\\alpha&HFF&\\fscy35\\t({t0},{t0+110},\\alpha&H00&\\fscy122)"
                            f"\\t({t0+110},{t0+220},\\fscy100)")
                    if destaque:
                        tags += f"\\c{dest}"
                        k = t0 + 320
                        while k + 360 < dur - 200:
                            tags += f"\\t({k},{k+180},\\fscy112\\bord{cont+3})\\t({k+180},{k+360},\\fscy100\\bord{cont})"
                            k += 900
                    out.append(f"{{{tags}}}{w}{{\\r\\an8}}")
        linhas.append(f"Dialogue: 0,{t_ass(t['de'])},{t_ass(t['ate'])},T,,0,0,0,,{cab_linha}{''.join(out)}")
    return cab + "\n".join(linhas) + "\n"


def pilula_png(texto, destino, fonte_ttf, cor_fundo, cor_texto, largura_max, altura_fonte):
    """Desenha a chamada final como uma pílula de cantos arredondados (PNG com transparência)."""
    from PIL import Image, ImageDraw, ImageFont
    fnt = ImageFont.truetype(str(fonte_ttf), altura_fonte)
    try:
        fnt.set_variation_by_name("Bold")
    except Exception:
        pass
    linhas = texto.split("\n")
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    caixas = [tmp.textbbox((0, 0), l, font=fnt) for l in linhas]
    lw = max(b[2] - b[0] for b in caixas)
    lh = max(b[3] - b[1] for b in caixas)
    esp = round(altura_fonte * 0.28)
    px, py = round(altura_fonte * 1.1), round(altura_fonte * 0.62)
    w = min(largura_max, lw + 2 * px)
    h = len(linhas) * lh + (len(linhas) - 1) * esp + 2 * py
    esc = 3  # desenha maior e reduz, para as bordas ficarem lisas
    img = Image.new("RGBA", (w * esc, h * esc), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w * esc - 1, h * esc - 1], radius=min(h, 2 * altura_fonte) * esc // 2, fill=cor_fundo)
    fnt_g = ImageFont.truetype(str(fonte_ttf), altura_fonte * esc)
    try:
        fnt_g.set_variation_by_name("Bold")
    except Exception:
        pass
    y = py * esc
    for l in linhas:
        b = d.textbbox((0, 0), l, font=fnt_g)
        d.text(((w * esc - (b[2] - b[0])) / 2 - b[0], y - b[1]), l, font=fnt_g, fill=cor_texto)
        y += (lh + esp) * esc
    img.resize((w, h), Image.LANCZOS).save(destino)


def cartela_final(F, L, W, H, fontes, base, tmp):
    """Cartela final da marca: logo entrando, linhas de apoio e chamada em pílula. Devolve o MP4."""
    d = float(F.get("duracao", 3))
    logo = (base / F["logo"]).resolve()
    fim_ass = tmp / "fim.ass"
    tam = round(H * 0.034)
    yl = round(H * 0.70)
    lin = [f"Dialogue: 0,0:00:00.35,{t_ass(d)},F,,0,0,0,,{{\\move({W//2},{yl+40},{W//2},{yl},0,260)\\fad(220,0)}}{t}" for t in F.get("linhas", [])]
    pil = None
    if F.get("chamada"):
        pil = tmp / "chamada.png"
        pilula_png(F["chamada"], pil, fontes / "Fredoka.ttf", L["cor_destaque"], F.get("fundo", "#073c4e"),
                   round(W * 0.84), round(H * 0.038))
    fim_ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: F,Montserrat,{tam},{cor_ass(L['cor'])},&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(lin) + "\n", encoding="utf-8")
    fim = tmp / "fim.mp4"
    lw = round(W * 0.86)
    entradas = ["-f", "lavfi", "-i", f"color=c={F.get('fundo', '#073c4e')}:s={W}x{H}:r=30:d={d}",
                "-loop", "1", "-framerate", "30", "-t", str(d), "-i", str(logo),
                "-f", "lavfi", "-t", str(d), "-i", "anullsrc=r=48000:cl=stereo"]
    fcf = (f"[1:v]scale={lw}:-1,colorkey=0x{F.get('fundo', '#073c4e').lstrip('#')}:0.09:0.06,format=rgba,"
           f"scale=w='{lw}*(0.82+0.18*min(1,t/0.35)+0.03*sin(min(1,t/0.35)*PI))':h=-1:eval=frame,"
           f"fade=in:st=0:d=0.3:alpha=1[lg];"
           f"[0:v][lg]overlay=x=(W-w)/2:y=H*0.35-h/2:eval=frame,subtitles='{fim_ass}':fontsdir='{fontes}'[bg]")
    if pil:
        entradas += ["-loop", "1", "-framerate", "30", "-t", str(d), "-i", str(pil)]
        # a pílula entra quicando (0,6 s) e depois "respira" devagar para chamar o clique
        fcf += (f";[3:v]format=rgba,scale=w='iw*if(lt(t,0.6),0.01,if(lt(t,0.85),0.6+0.5*(t-0.6)/0.25,"
                f"if(lt(t,1.0),1.1-0.1*(t-0.85)/0.15,1+0.035*sin((t-1)*2*PI*1.2))))':h=-1:eval=frame[pl];"
                f"[bg][pl]overlay=x=(W-w)/2:y=H*0.80-h/2:eval=frame,setsar=1[v]")
    else:
        fcf += ";[bg]setsar=1[v]"
    rodar(["ffmpeg", "-y", *entradas, "-filter_complex", fcf,
           "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
           "-t", str(d), str(fim)])
    return fim


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("roteiro", type=Path)
    ap.add_argument("--saida", type=Path, required=True)
    a = ap.parse_args()
    R = json.loads(a.roteiro.read_text(encoding="utf-8"))
    base = a.roteiro.parent
    est = json.loads((AQUI / R.get("estilo", "estilos/estofados.json")).read_text(encoding="utf-8"))
    L = est["legenda"]
    W, H = 1080, 1920
    v = float(R.get("velocidade", 1.0))
    z = float(R.get("zoom", 1.0))
    fontes = AQUI / "fontes"

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bruto = (base / R["bruto"]).resolve()
        # 1. trechos + velocidade + enquadramento 9:16 + leve zoom progressivo
        fc, rot = [], []
        for i, (s, e) in enumerate(R["trechos"]):
            fc.append(f"[0:v]trim={s}:{e},setpts=(PTS-STARTPTS)/{v}[v{i}]")
            fc.append(f"[0:a]atrim={s}:{e},asetpts=PTS-STARTPTS,atempo={v}[a{i}]")
            rot.append(f"[v{i}][a{i}]")
        n = len(R["trechos"])
        fc.append(f"{''.join(rot)}concat=n={n}:v=1:a=1[vc][ac]")
        fc.append(f"[vc]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},"
                  f"scale=w='{W}*(1+({z}-1)*t/30)':h=-2:eval=frame:flags=bicubic,crop={W}:{H},"
                  f"unsharp=5:5:0.6,eq=contrast=1.06:saturation=1.08,fps=30,setsar=1[vz]")
        ass = tmp / "t.ass"
        ass.write_text(ass_textos(R["textos"], L, W, H), encoding="utf-8")
        fc.append(f"[vz]subtitles='{ass}':fontsdir='{fontes}'[v]")
        fc.append(f"[ac]loudnorm=I=-16:TP=-1.5,aresample=48000,aformat=channel_layouts=stereo[a]")
        corpo = tmp / "corpo.mp4"
        rodar(["ffmpeg", "-y", "-i", str(bruto), "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", str(corpo)])

        if not R.get("final"):
            rodar(["ffmpeg", "-y", "-i", str(corpo), "-c", "copy", "-movflags", "+faststart", str(a.saida)])
            return
        # 2. cartela final
        fim = cartela_final(R["final"], L, W, H, fontes, base, tmp)
        # 3. junta com transição
        dur = float(rodar(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(corpo)]).stdout)
        off = max(0.0, dur - 0.4)
        rodar(["ffmpeg", "-y", "-i", str(corpo), "-i", str(fim), "-filter_complex",
               f"[0:v][1:v]xfade=transition=fade:duration=0.4:offset={off:.3f}[v];[0:a][1:a]acrossfade=d=0.4[a]",
               "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-movflags", "+faststart", str(a.saida)])


if __name__ == "__main__":
    main()
