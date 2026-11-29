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
    for t in textos:
        partes = t["texto"].split("*")
        txt = "".join((f"{{\\c{dest}}}{p}{{\\r}}" if i % 2 else p) for i, p in enumerate(partes))
        txt = txt.replace("\n", "\\N")
        pop = "{\\fscx80\\fscy80\\t(0,120,\\fscx100\\fscy100)}"
        linhas.append(f"Dialogue: 0,{t_ass(t['de'])},{t_ass(t['ate'])},T,,0,0,0,,{pop}{txt}")
    return cab + "\n".join(linhas) + "\n"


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
        F = R["final"]
        d = float(F.get("duracao", 3))
        logo = (base / F["logo"]).resolve()
        fim_ass = tmp / "fim.ass"
        tam = round(H * 0.034)
        lin = [f"Dialogue: 0,0:00:00.30,{t_ass(d)},F,,0,0,0,,{{\\pos({W//2},{round(H*0.74)})}}{t}" for t in F.get("linhas", [])]
        if F.get("chamada"):
            lin.append(f"Dialogue: 0,0:00:00.60,{t_ass(d)},C,,0,0,0,,{{\\pos({W//2},{round(H*0.82)})\\fscx80\\fscy80\\t(0,150,\\fscx100\\fscy100)}}{F['chamada']}")
        fim_ass.write_text(f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: F,Montserrat,{tam},{cor_ass(L['cor'])},&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1
Style: C,{L['fonte']},{round(tam*1.25)},{cor_ass(F.get('fundo', '#073c4e'))},&H00FFFFFF,{cor_ass(L['cor_destaque'])},{cor_ass(L['cor_destaque'])},-1,0,0,0,100,100,0,0,3,{round(tam*.55)},0,5,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(lin) + "\n", encoding="utf-8")
        fim = tmp / "fim.mp4"
        lw = round(W * 0.86)
        rodar(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={F.get('fundo', '#073c4e')}:s={W}x{H}:r=30:d={d}",
               "-loop", "1", "-t", str(d), "-i", str(logo),
               "-f", "lavfi", "-t", str(d), "-i", "anullsrc=r=48000:cl=stereo",
               "-filter_complex",
               f"[1:v]scale={lw}:-1,colorkey=0x{F.get('fundo', '#073c4e').lstrip('#')}:0.09:0.06,format=rgba,fade=in:st=0:d=0.35:alpha=1[lg];"
               f"[0:v][lg]overlay=(W-w)/2:H*0.36-h/2,subtitles='{fim_ass}':fontsdir='{fontes}',setsar=1[v]",
               "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac",
               "-shortest", str(fim)])
        # 3. junta com transição
        dur = float(rodar(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(corpo)]).stdout)
        off = max(0.0, dur - 0.4)
        rodar(["ffmpeg", "-y", "-i", str(corpo), "-i", str(fim), "-filter_complex",
               f"[0:v][1:v]xfade=transition=fade:duration=0.4:offset={off:.3f}[v];[0:a][1:a]acrossfade=d=0.4[a]",
               "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-movflags", "+faststart", str(a.saida)])


if __name__ == "__main__":
    main()
