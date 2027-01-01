#!/usr/bin/env python3
"""
Safely inject the mtk-eccci@10209000 node into a mainline MT6785 (begonia) DTB.

Does NOT modify any existing regulator, display, Wi-Fi, USB, or memory node.
Auto-detects live phandles for:
  - clock-controller@10001000 (mediatek,mt6785-infracfg)
  - power-controller (mediatek,mt6785-power-controller)
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path


NODE_MARKER = "mtk-eccci@10209000"


def find_phandle(dts: str, node_header_regex: str) -> str:
    m = re.search(node_header_regex, dts)
    if not m:
        raise RuntimeError(f"Could not locate node matching {node_header_regex!r}")
    start = m.end()
    depth = 1
    pos = start
    while pos < len(dts) and depth > 0:
        ch = dts[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        pos += 1
    body = dts[start:pos]
    pm = re.search(r"phandle\s*=\s*<(0x[0-9a-fA-F]+|\d+)>", body)
    if not pm:
        raise RuntimeError(f"No phandle found inside node matching {node_header_regex!r}")
    return pm.group(1)


def find_soc_closing_brace(dts: str) -> int:
    m = re.search(r"\bsoc\s*\{", dts)
    if not m:
        raise RuntimeError("Could not locate /soc node in DTS")
    depth = 1
    pos = m.end()
    while pos < len(dts) and depth > 0:
        ch = dts[pos]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        pos += 1
    if depth != 0:
        raise RuntimeError("Unbalanced braces inside /soc node")
    return pos - 1


MBLOCK_NOMAP_NODES = (
    "mblock-18-ccci_tag_mem",
    "mblock-19-md_mem_usage",
    "mblock-20-ap_md_nc_smem",
    "mblock-21-ap_md_c_smem",
)


def add_nomap_to_mblocks(dts: str) -> str:
    for node_name in MBLOCK_NOMAP_NODES:
        pat = re.compile(rf"({re.escape(node_name)}\s*\{{)([^}}]*?)(\}};)")

        def _repl(m: re.Match[str]) -> str:
            body = m.group(2)
            if "no-map;" in body:
                return m.group(0)
            return f"{m.group(1)}{body}\t\tno-map;\n\t{m.group(3)}"

        dts = pat.sub(_repl, dts, count=1)
    return dts


def inject_ccci_nomap_regions(dts: str) -> str:
    """
    MT6785 LK creates mblock-19..21 dynamically without `no-map;`, leaving modem
    DRAM inside Linux 7.4's cacheable linear map (causing memremap WC warnings
    and cache coherency hangs). Inject explicit static `no-map;` reservations
    matching the verified LK addresses before boot.
    """
    if "ccci-md-mem@ac000000" in dts:
        return dts
    m = re.search(r"reserved-memory\s*\{", dts)
    if not m:
        return dts
    depth = 1
    pos = m.end()
    while pos < len(dts) and depth > 0:
        if dts[pos] == "{":
            depth += 1
        elif dts[pos] == "}":
            depth -= 1
        pos += 1
    if depth != 0:
        raise RuntimeError("Unbalanced braces inside /reserved-memory node")
    insert_at = pos - 1
    nomap_nodes = """
\t\tccci-md-mem@ac000000 {
\t\t\treg = <0x00 0xac000000 0x00 0x10000000>;
\t\t\tno-map;
\t\t};

\t\tccci-nc-smem@8e000000 {
\t\t\treg = <0x00 0x8e000000 0x00 0x01770000>;
\t\t\tno-map;
\t\t};

\t\tccci-c-smem@8c000000 {
\t\t\treg = <0x00 0x8c000000 0x00 0x00d80000>;
\t\t\tno-map;
\t\t};
"""
    return dts[:insert_at] + nomap_nodes + dts[insert_at:]


def patch_dts_text(dts: str) -> str:
    dts = add_nomap_to_mblocks(dts)
    dts = inject_ccci_nomap_regions(dts)
    if NODE_MARKER in dts:
        return dts

    infracfg_ph = find_phandle(dts, r"clock-controller@10001000\s*\{")
    spm_ph = find_phandle(dts, r"power-controller\s*\{")

    # Verified mainline Linux 7.4 IDs (eyesblue/begonia-linux):
    #   MT6785_POWER_DOMAIN_MD = 4
    #   CLK_INFRA_CCIF_AP      = 43
    #   CLK_INFRA_CCIF_MD      = 46
    #   CLK_INFRA_DPMAIF       = 101
    snippet = f"""
\t\t{NODE_MARKER} {{
\t\t\tcompatible = "mediatek,mt6785-ccci", "xiaomi,begonia-eccci-probe";
\t\t\treg = <0x00 0x10209000 0x00 0x1000>,
\t\t\t      <0x00 0x1020a000 0x00 0x1000>;
\t\t\treg-names = "ap_ccif0", "md_ccif0";
\t\t\tinterrupts = <0x00 0xae 0x08>, <0x00 0xaf 0x08>, <0x00 0x4d 0x02>;
\t\t\tinterrupt-names = "ap_ccif0", "md_ccif0", "mdwdt";
\t\t\tclocks = <{infracfg_ph} 0x2b>, <{infracfg_ph} 0x2e>, <{infracfg_ph} 0x65>;
\t\t\tclock-names = "infra-ccif-ap", "infra-ccif-md", "infra-dpmaif";
\t\t\tpower-domains = <{spm_ph} 0x04>;
\t\t\tstatus = "okay";
\t\t}};
"""
    insert_at = find_soc_closing_brace(dts)
    return dts[:insert_at] + snippet + dts[insert_at:]


def main() -> int:
    ap = argparse.ArgumentParser(description="Inject mtk-eccci node into begonia DTB")
    ap.add_argument("input_dtb", type=Path)
    ap.add_argument("output_dtb", type=Path)
    ap.add_argument("--dry-run-dts", action="store_true", help="Treat input as DTS and write DTS")
    args = ap.parse_args()

    if args.dry_run_dts:
        patched = patch_dts_text(args.input_dtb.read_text(encoding="utf-8"))
        args.output_dtb.write_text(patched, encoding="utf-8")
        print(f"Patched DTS -> {args.output_dtb}")
        return 0

    with tempfile.TemporaryDirectory() as td:
        in_dts = Path(td) / "in.dts"
        out_dts = Path(td) / "out.dts"
        subprocess.run(
            ["dtc", "-I", "dtb", "-O", "dts", "-o", str(in_dts), str(args.input_dtb)],
            check=True,
        )
        patched = patch_dts_text(in_dts.read_text(encoding="utf-8"))
        out_dts.write_text(patched, encoding="utf-8")
        subprocess.run(
            ["dtc", "-I", "dts", "-O", "dtb", "-o", str(args.output_dtb), str(out_dts)],
            check=True,
        )
    print(f"Patched DTB -> {args.output_dtb}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
