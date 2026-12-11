#!/usr/bin/env python3
"""Offline comparison of retained PresenConvert benchmark outputs."""
import argparse
import base64
import io
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image
from security_limits import open_bitmap, REFERENCE_IMAGE_FORMATS


def slides(path):
    # Exporter writes one JSON array; never execute the embedded JavaScript.
    text = path.read_text(encoding="utf-8")
    marker = "const slides="
    start = text.index(marker) + len(marker)
    items, end = json.JSONDecoder().raw_decode(text, start)
    if not isinstance(items, list) or text[end:end+1] != ";":
        raise ValueError("Unexpected presentation format")
    return items


def image_uri(uri):
    prefix, data = uri.split(",", 1)
    if prefix not in ("data:image/png;base64", "data:image/jpeg;base64"):
        raise ValueError("Unexpected image URI")
    with open_bitmap(io.BytesIO(base64.b64decode(data, validate=True)), REFERENCE_IMAGE_FORMATS) as im:
        return im.convert("RGB")


def metrics(a, b):
    if a.size != b.size:
        return {"same_dimensions": False, "dimensions": [list(a.size), list(b.size)]}
    x = np.asarray(a, dtype=np.float64)
    y = np.asarray(b, dtype=np.float64)
    delta = x-y
    mse = float(np.mean(delta**2))
    # Local-window SSIM, non-overlapping 8x8 blocks, including edge blocks.
    # This is a block SSIM variant, not Gaussian sliding-window SSIM.
    h,w = x.shape[:2]
    scores = []
    weights = []
    for hh in (h//8*8,):
        for ww in (w//8*8,):
            if hh and ww:
                u=x[:hh,:ww].reshape(hh//8,8,ww//8,8,3)
                v=y[:hh,:ww].reshape(hh//8,8,ww//8,8,3)
                scores.append(block_ssim(u,v,(1,3)))
                weights.append(hh*ww)
            for u,v in ((x[hh:],y[hh:]),(x[:hh,ww:],y[:hh,ww:])):
                if u.size:
                    scores.append(block_ssim(u,v,(0,1)))
                    weights.append(u.shape[0]*u.shape[1])
    return {"same_dimensions": True, "dimensions": list(a.size),
            "identical_pixels": bool(mse == 0),
            "changed_pixel_fraction": float(np.mean(np.any(delta != 0, axis=2))),
            "mae": float(np.mean(np.abs(delta))),
            "psnr_db": None if mse == 0 else 10*math.log10(255**2/mse),
            "ssim_block8": float(np.average(scores,weights=weights))}


def block_ssim(x,y,axes):
    mx=x.mean(axis=axes,keepdims=True); my=y.mean(axis=axes,keepdims=True)
    vx=((x-mx)**2).mean(axis=axes); vy=((y-my)**2).mean(axis=axes)
    cov=((x-mx)*(y-my)).mean(axis=axes)
    mx=mx.squeeze(axis=axes); my=my.squeeze(axis=axes)
    c1=(.01*255)**2; c2=(.03*255)**2
    return float(np.mean(((2*mx*my+c1)*(2*cov+c2))/((mx**2+my**2+c1)*(vx+vy+c2))))


def save_difference(a,b,path):
    delta=np.abs(np.asarray(a,dtype=np.int16)-np.asarray(b,dtype=np.int16))
    with Image.fromarray(np.minimum(delta*4,255).astype(np.uint8)) as image:
        image.save(path)


def compare(a,b,folder,label,threshold,save_diffs,*,kind="static"):
    result=metrics(a,b)
    result["comparison_kind"]=kind
    if kind=="poster" and not result["same_dimensions"]:
        # Only compare at the smaller native resolution, never upscale.
        # Require matching aspect ratio (allow one pixel of rounding).
        aw,ah=a.size; bw,bh=b.size
        aspect_ok=abs(aw*bh-bw*ah)<=max(aw,ah,bw,bh)
        result["aspect_ratio_compatible"]=aspect_ok
        result["review"]=True
        if aspect_ok:
            target=a.size if aw*ah<=bw*bh else b.size
            with a.resize(target,Image.Resampling.LANCZOS) as x, b.resize(target,Image.Resampling.LANCZOS) as y:
                result["normalized"]=metrics(x,y)
                result["normalized"]["resampler"]="LANCZOS"
                result["review"]=result["normalized"]["ssim_block8"]<threshold
                if save_diffs and result["review"]:
                    save_difference(x,y,folder/(label+"-normalized.png"))
        return result
    if kind=="static":
        result["review"]=not result.get("identical_pixels",False)
    else:
        result["review"]=not result["same_dimensions"] or result.get("ssim_block8",0)<threshold
    if save_diffs and result["review"] and result["same_dimensions"]:
        save_difference(a,b,folder/(label+".png"))
    return result


def output_file(root,row,suffix):
    folder=root/row["run_dir"]/"output"
    files=list(folder.rglob("*"+suffix))
    if len(files)!=1:
        raise ValueError("Expected exactly one "+suffix+" output")
    return files[0]


def read_runs(root):
    rows=json.loads((root/"runs.json").read_text())
    result={}
    for row in rows:
        if row["scenario"]!="A" or row["repetition"]!=1:
            continue
        if not row["ok"] or row["source"] in result:
            raise ValueError("Failed or duplicated benchmark input")
        result[row["source"]]=row
    if not result:
        raise ValueError("No successful scenario A runs")
    return result


def pdf_pages(path,folder):
    prefix=folder/"page"
    subprocess.run(["pdftoppm","-r","144","-png",str(path),str(prefix)],
                   check=True,timeout=600,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    return sorted(folder.glob("page-*.png"),key=lambda p:int(p.stem.rsplit("-",1)[1]))


def compare_input(root5,root6,row5,row6,out,threshold,save_diffs):
    a=slides(output_file(root5,row5,".html"))
    b=slides(output_file(root6,row6,".html"))
    report={"html_counts":[len(a),len(b)],"html":[],"pdf":[]}
    for i,(u,v) in enumerate(zip(a,b),1):
        item={"page":i,"type":u.get("type"),"structure_equal":(u.get("type"),u.get("title"))==(v.get("type"),v.get("title"))}
        if item["structure_equal"]:
            field="data" if u["type"]=="image" else "poster"
            p,q=u.get(field),v.get(field)
            if p and q:
                with image_uri(p) as x,image_uri(q) as y:
                    item.update(compare(x,y,out,f"html-{i:03}",threshold,save_diffs,kind="static" if u["type"]=="image" else "poster"))
            else:
                item["review"]=bool(p)!=bool(q) or u["type"]=="image"
                item["both_missing"]=not p and not q
        else:
            item["review"]=True
        report["html"].append(item)
    del a,b
    with tempfile.TemporaryDirectory(prefix="presenconvert-visual-") as tmp:
        d5=Path(tmp)/"a";d6=Path(tmp)/"b";d5.mkdir();d6.mkdir()
        p5=pdf_pages(output_file(root5,row5,".pdf"),d5)
        p6=pdf_pages(output_file(root6,row6,".pdf"),d6)
        report["pdf_counts"]=[len(p5),len(p6)]
        for i,(p,q) in enumerate(zip(p5,p6),1):
            with open_bitmap(p,("PNG",)) as x,open_bitmap(q,("PNG",)) as y:
                with x.convert("RGB") as a,y.convert("RGB") as b:
                    kind="static" if i>len(report["html"]) or report["html"][i-1]["type"]!="video" else "video_page"
                    report["pdf"].append({"page":i,**compare(a,b,out,f"pdf-{i:03}",threshold,save_diffs,kind=kind)})
    report["review"]=report["html_counts"][0]!=report["html_counts"][1] or report["pdf_counts"][0]!=report["pdf_counts"][1] or any(x["review"] for x in report["html"]+report["pdf"])
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("rc5",type=Path);p.add_argument("rc6",type=Path)
    p.add_argument("--saida",type=Path,required=True)
    p.add_argument("--ssim",type=float,default=.995)
    p.add_argument("--diferencas",action="store_true",help="Save private difference PNGs locally")
    args=p.parse_args()
    if not 0<=args.ssim<=1 or not shutil.which("pdftoppm"):
        p.error("Require pdftoppm (Poppler) and SSIM threshold between 0 and 1")
    a=read_runs(args.rc5);b=read_runs(args.rc6)
    if a.keys()!=b.keys():
        p.error("Different input sets")
    args.saida.mkdir(parents=True,exist_ok=False)
    report={"schema":2,"ssim_threshold":args.ssim,"pdf_dpi":144,"inputs":[]}
    for i,name in enumerate(a,1):
        folder=args.saida/f"input-{i:02}";folder.mkdir()
        try:
            r=compare_input(args.rc5,args.rc6,a[name],b[name],folder,args.ssim,args.diferencas)
        except Exception as exc:
            r={"error_type":type(exc).__name__,"review":True}
        report["inputs"].append({"input":i,**r})
        (args.saida/"visual-report.json").write_text(json.dumps(report,indent=2)+"\n")
        print(f"[{i}/{len(a)}] "+("REVISAR" if r["review"] else "OK"),flush=True)
    return int(any(r["review"] for r in report["inputs"]))


if __name__=="__main__":
    raise SystemExit(main())
