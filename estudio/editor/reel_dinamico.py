#!/usr/bin/env python3
"""Reel dinâmico a partir de cenas: cortes com rampa de velocidade, zoom de impacto,
congelamento com zoom na diferença (etiquetas LIMPO / SUJO), flash, tremor, efeitos
sonoros e a cartela final da marca.

Uso:  python3 reel_dinamico.py roteiro.json --saida reel.mp4

Cada cena:
  {"tipo": "clipe", "de": 0, "ate": 2, "vel": 1, "zoom": [1.8, 1.15], "centro": [0.35, 0.6],
   "tremor": 0.3, "flash": false, "texto": "ESSA CADEIRA\\n*PARECIA* LIMPA..."}
  {"tipo": "congela", "em": 4.2, "dur": 2.3, "zoom": [1, 1.9], "centro": [0.42, 0.63], "flash": true,
   "texto": "OLHA A *DIFERENÇA*",
   "etiquetas": [{"texto": "LIMPO", "ponto": [200, 620], "estilo": "limpo", "de": 0.6}]}
`centro` vai de 0 a 1 no quadro do bruto; `ponto` é em pixels do bruto.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from montar_reel import AQUI, ass_textos, cartela_final, pilula_png, rodar

W, H, FPS = 1080, 1920, 30


def dimensoes(p):
    r = rodar(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
               "-of", "csv=p=0", str(p)])
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def zoompan(z0, z1, cx, cy, dur_zoom, tremor):
    nz = max(1, round(dur_zoom * FPS))
    u = f"min(1,on/{nz})"
    ease = f"({u})*({u})*(3-2*({u}))"
    z = f"{z0}+({z1}-{z0})*{ease}"
    shake = f"+if(lt(on,{round(tremor*FPS)}),iw*0.012*sin(on*2.7),0)" if tremor else ""
    x = f"max(0,min(iw-iw/zoom,{cx}*iw-iw/zoom/2{shake}))"
    y = f"max(0,min(ih-ih/zoom,{cy}*ih-ih/zoom/2))"
    return f"zoompan=z='{z}':x='{x}':y='{y}':d=1:s={W}x{H}:fps={FPS}"


def mapear(ponto, z, centro, bw, bh):
    """Ponto do bruto -> posição na tela depois do zoom final."""
    out = []
    for p, c, b, S in ((ponto[0], centro[0], bw, W), (ponto[1], centro[1], bh, H)):
        jan = b / z
        o = max(0, min(b - jan, c * b - jan / 2))
        out.append(round((p - o) * S / jan))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("roteiro", type=Path)
    ap.add_argument("--saida", type=Path, required=True)
    a = ap.parse_args()
    R = json.loads(a.roteiro.read_text(encoding="utf-8"))
    base = a.roteiro.parent
    est = json.loads((AQUI / R.get("estilo", "estilos/estofados.json")).read_text(encoding="utf-8"))
    L = est["legenda"]
    fontes = AQUI / "fontes"
    bruto = (base / R["bruto"]).resolve()
    bw, bh = dimensoes(bruto)
    up = f"scale={W*2}:{H*2}:flags=lanczos,setsar=1"
    cor_dir = "eq=contrast=1.07:saturation=1.1,unsharp=5:5:0.7"

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        partes, textos, etiquetas, sons = [], [], [], []
        t = 0.0
        for i, c in enumerate(R["cenas"]):
            z0, z1 = c.get("zoom", [1, 1])
            cx, cy = c.get("centro", [0.5, 0.5])
            out = tmp / f"c{i}.mp4"
            flash = ",fade=in:st=0:d=0.14:color=white" if c.get("flash") else ""
            if c["tipo"] == "clipe":
                vel = float(c.get("vel", 1))
                dur = (c["ate"] - c["de"]) / vel
                zp = zoompan(z0, z1, cx, cy, c.get("dur_zoom", dur), c.get("tremor", 0))
                rodar(["ffmpeg", "-y", "-ss", str(c["de"]), "-t", str(c["ate"] - c["de"]), "-i", str(bruto),
                       "-vf", f"setpts=(PTS-STARTPTS)/{vel},fps={FPS},{up},{zp},{cor_dir}{flash}",
                       "-an", "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}", str(out)])
                if vel >= 2:
                    sons.append(("whoosh", t))
            else:
                dur = float(c["dur"])
                quadro = tmp / f"q{i}.png"
                rodar(["ffmpeg", "-y", "-ss", str(c["em"]), "-i", str(bruto), "-frames:v", "1", str(quadro)])
                zp = zoompan(z0, z1, cx, cy, c.get("dur_zoom", 0.55), c.get("tremor", 0))
                rodar(["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}", "-i", str(quadro),
                       "-vf", f"{up},{zp},{cor_dir}{flash}", "-an", "-c:v", "libx264", "-crf", "17",
                       "-pix_fmt", "yuv420p", "-t", f"{dur:.3f}", str(out)])
                sons.append(("impacto", t))
                for e in c.get("etiquetas", []):
                    x, y = mapear(e["ponto"], z1, (cx, cy), bw, bh)
                    etiquetas.append({**e, "x": x, "y": y, "t0": t + e.get("de", 0.6), "t1": t + dur - 0.12})
                    sons.append(("pop", t + e.get("de", 0.6)))
            if c.get("flash") and c["tipo"] == "clipe":
                sons.append(("whoosh", t))
            if c.get("texto"):
                textos.append({"de": t + 0.02, "ate": t + dur - 0.05, "texto": c["texto"]})
            partes.append(out)
            t += dur
        total = t

        # 1. junta as cenas + textos animados + etiquetas
        ass = tmp / "t.ass"
        ass.write_text(ass_textos(textos, L, W, H), encoding="utf-8")
        ent = []
        for p in partes:
            ent += ["-i", str(p)]
        n = len(partes)
        fc = [f"{''.join(f'[{k}:v]' for k in range(n))}concat=n={n}:v=1:a=0[cv]",
              f"[cv]subtitles='{ass}':fontsdir='{fontes}'[v0]"]
        cores = {"limpo": (L["cor_destaque"], "#0F2E3D"), "sujo": ("#FAF8F5", "#0F2E3D"),
                 "alerta": ("#E8553B", "#FAF8F5")}
        ultimo = "v0"
        for k, e in enumerate(etiquetas):
            png = tmp / f"e{k}.png"
            bg, fg = cores.get(e.get("estilo", "limpo"), cores["limpo"])
            pilula_png(e["texto"], png, fontes / "Fredoka.ttf", bg, fg, W, round(H * 0.03))
            idx = n + k
            ent += ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.3f}", "-i", str(png)]
            u = f"(t-{e['t0']:.3f})"
            pop = (f"if(lt({u},0),0.01,if(lt({u},0.14),0.3+0.85*{u}/0.14,"
                   f"if(lt({u},0.24),1.15-0.15*({u}-0.14)/0.10,1)))")
            fc.append(f"[{idx}:v]format=rgba,scale=w='iw*{pop}':h=-1:eval=frame[p{k}]")
            fc.append(f"[{ultimo}][p{k}]overlay=x={e['x']}-w/2:y={e['y']}-h/2:eval=frame:"
                      f"enable='between(t,{e['t0']:.3f},{e['t1']:.3f})'[v{k+1}]")
            ultimo = f"v{k+1}"
        corpo_v = tmp / "corpo_v.mp4"
        rodar(["ffmpeg", "-y", *ent, "-filter_complex", ";".join(fc), "-map", f"[{ultimo}]",
               "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-t", f"{total:.3f}", str(corpo_v)])

        # 2. áudio: som ambiente do bruto baixinho + efeitos (whoosh, impacto, pop)
        sfx = {
            "whoosh": "anoisesrc=d=0.38:c=pink:a=0.9,highpass=f=500,lowpass=f=4500,afade=t=in:d=0.18,afade=t=out:st=0.2:d=0.18,volume=0.55",
            "impacto": "sine=f=70:d=0.35,afade=t=out:st=0.02:d=0.33,volume=1.6",
            "pop": "sine=f=950:d=0.09,afade=t=out:st=0.01:d=0.08,volume=0.45",
        }
        aent = ["-stream_loop", "-1", "-i", str(bruto)]
        af = [f"[0:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,volume={R.get('volume_ambiente', 0.3)},"
              f"aresample=48000,aformat=channel_layouts=stereo[bed]"]
        mix = ["[bed]"]
        for k, (tipo, ts) in enumerate(sons):
            aent += ["-f", "lavfi", "-i", sfx[tipo]]
            ms = max(0, round(ts * 1000))
            af.append(f"[{k+1}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={ms}|{ms}[s{k}]")
            mix.append(f"[s{k}]")
        af.append(f"{''.join(mix)}amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.9[a]")
        corpo = tmp / "corpo.mp4"
        rodar(["ffmpeg", "-y", *aent, "-i", str(corpo_v), "-filter_complex", ";".join(af),
               "-map", f"{len(sons)+1}:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-t", f"{total:.3f}", str(corpo)])

        # 3. cartela final + transição
        if R.get("final"):
            fim = cartela_final(R["final"], L, W, H, fontes, base, tmp)
            off = max(0.0, total - 0.35)
            rodar(["ffmpeg", "-y", "-i", str(corpo), "-i", str(fim), "-filter_complex",
                   f"[0:v][1:v]xfade=transition=zoomin:duration=0.35:offset={off:.3f}[v];[0:a][1:a]acrossfade=d=0.35[a]",
                   "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-crf", "19", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-movflags", "+faststart", str(a.saida)])
        else:
            rodar(["ffmpeg", "-y", "-i", str(corpo), "-c", "copy", "-movflags", "+faststart", str(a.saida)])
        print(f"Pronto: {a.saida} ({total:.1f}s + cartela)")


if __name__ == "__main__":
    main()
