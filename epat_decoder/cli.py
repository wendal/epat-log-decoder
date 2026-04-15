"""CLI entry point for epat-decode tool."""

import argparse
import sys
from pathlib import Path

from . import __version__
from .comdb_parser import parse_comdb
from .ulf_decoder import UlfDecoder, CSV_COLUMNS


def _log(msg: str, verbose: bool) -> None:
    """Print to stderr when verbose is enabled."""
    if verbose:
        print(msg, file=sys.stderr)


def cmd_decode(args: argparse.Namespace) -> int:
    """Execute the 'decode' subcommand: ULF → CSV."""
    ulf_path = Path(args.input)
    comdb_path = Path(args.comdb)

    if not ulf_path.exists():
        print(f"Error: ULF file not found: {ulf_path}", file=sys.stderr)
        return 1
    if not comdb_path.exists():
        print(f"Error: comdb file not found: {comdb_path}", file=sys.stderr)
        return 1

    _log(f"Loading comdb: {comdb_path}", args.verbose)
    exact_defs, base_defs = parse_comdb(comdb_path)
    _log(f"Loaded {len(exact_defs)} log definitions", args.verbose)

    decoder = UlfDecoder(exact_defs, base_defs)
    records = decoder.decode_file(ulf_path)
    matched = sum(1 for r in records if r.get("matched"))
    total = len(records)
    _log(f"Decoded {total} records, matched {matched}/{total}", args.verbose)

    if args.output:
        decoder.to_csv(records, args.output)
        _log(f"Wrote {total} records to {args.output}", args.verbose)
    else:
        import csv
        import io

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
        sys.stdout.write(buf.getvalue())

    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    """Execute the 'convert' subcommand: rawlog.bin → CSV/SigLog/PCAP.

    Uses EPAT GUI automation to import the bin file and export data.
    Always starts a fresh EPAT instance and closes it when done.
    """
    bin_path = Path(args.input)
    comdb_path = Path(args.comdb)

    if not bin_path.exists():
        print(f"Error: input file not found: {bin_path}", file=sys.stderr)
        return 1
    if not comdb_path.exists():
        print(f"Error: comdb file not found: {comdb_path}", file=sys.stderr)
        return 1

    method = getattr(args, "method", "native")

    try:
        from .epat_automation import EpatController
    except ImportError as e:
        print(
            f"Error: convert requires pywin32 and pyautogui. "
            f"Install with: pip install epat-log-decoder[automation]\n{e}",
            file=sys.stderr,
        )
        return 2

    epat_dir = _find_epat_dir(args.epat_dir)
    if not epat_dir:
        print(
            "Error: EPAT installation not found. "
            "Use --epat-dir to specify the path.",
            file=sys.stderr,
        )
        return 2

    _log(f"Using EPAT at: {epat_dir}", args.verbose)

    controller = EpatController(str(epat_dir))
    try:
        # Update comdb database before starting EPAT
        _log(f"Setting comdb: {comdb_path}", args.verbose)
        controller.set_comdb(str(comdb_path.resolve()))

        _log("Starting EPAT...", args.verbose)
        controller.start_or_attach()

        _log(f"Importing {bin_path}...", args.verbose)
        ulf_path = controller.import_file(str(bin_path.resolve()))
        _log(f"ULF generated: {ulf_path}", args.verbose)

        if method == "native":
            output = args.output
            if not output:
                output = str(bin_path.with_suffix(".csv"))
            _log("Exporting CSV via EPAT native menu...", args.verbose)
            csv_path = controller.save_csv_via_menu(output)
            _log(f"CSV saved: {csv_path}", args.verbose)

        # Export SigLog text if requested
        if args.siglog:
            siglog_path = args.siglog
            _log(f"Exporting SigLog text to {siglog_path}...", args.verbose)
            controller.save_siglog_text(siglog_path)
            _log(f"SigLog saved: {siglog_path}", args.verbose)

        # Export PCAP if requested
        if args.pcap:
            pcap_path = args.pcap
            _log(f"Exporting PCAP to {pcap_path}...", args.verbose)
            controller.save_pcap(pcap_path)
            _log(f"PCAP saved: {pcap_path}", args.verbose)

        if method == "native":
            return 0

    except Exception as e:
        print(f"Error: EPAT automation failed: {e}", file=sys.stderr)
        return 2
    finally:
        controller.close()

    # method == "decode": parse ULF with our decoder
    comdb_path = Path(args.comdb)
    _log(f"Loading comdb: {comdb_path}", args.verbose)
    exact_defs, base_defs = parse_comdb(comdb_path)
    decoder = UlfDecoder(exact_defs, base_defs)
    records = decoder.decode_file(ulf_path)
    matched = sum(1 for r in records if r.get("matched"))
    _log(f"Decoded {len(records)} records, matched {matched}/{len(records)}", args.verbose)

    if args.output:
        decoder.to_csv(records, args.output)
        _log(f"Wrote {len(records)} records to {args.output}", args.verbose)
    else:
        import csv
        import io

        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
        sys.stdout.write(buf.getvalue())

    return 0


def _find_epat_dir(explicit: str | None) -> Path | None:
    """Resolve EPAT installation directory (the Bin folder containing EPAT.exe)."""
    if explicit:
        p = Path(explicit)
        if (p / "EPAT.exe").exists():
            return p
        if (p / "Bin" / "EPAT.exe").exists():
            return p / "Bin"
        return None

    import glob

    candidates = [
        *glob.glob(r"D:\tools\EPAT_*"),
        *glob.glob(r"C:\Program Files\EPAT*"),
        *glob.glob(r"C:\Program Files (x86)\EPAT*"),
    ]
    for c in candidates:
        p = Path(c)
        if (p / "EPAT.exe").exists():
            return p
        if (p / "Bin" / "EPAT.exe").exists():
            return p / "Bin"

    if Path("EPAT.exe").exists():
        return Path(".")

    return None


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser with all subcommands."""
    parser = argparse.ArgumentParser(
        prog="epat-decode",
        description="Decode EigenComm EPAT diagnostic logs",
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # --- decode subcommand ---
    p_decode = subparsers.add_parser("decode", help="Decode a ULF file to CSV")
    p_decode.add_argument("input", help="Path to ULF file")
    p_decode.add_argument("-c", "--comdb", required=True, help="Path to comdb.txt")
    p_decode.add_argument("-o", "--output", help="Output CSV path (default: stdout)")
    p_decode.add_argument("-v", "--verbose", action="store_true", help="Verbose output")

    # --- convert subcommand ---
    p_convert = subparsers.add_parser(
        "convert", help="Convert rawlog.bin to CSV via EPAT"
    )
    p_convert.add_argument("input", help="Path to rawlog.bin")
    p_convert.add_argument(
        "-c", "--comdb", required=True,
        help="Path to comdb.txt matching the firmware that produced the logs",
    )
    p_convert.add_argument("-o", "--output", help="Output CSV path (default: input.csv)")
    p_convert.add_argument(
        "--siglog", metavar="PATH",
        help="Export SigLog text to this file path",
    )
    p_convert.add_argument(
        "--pcap", metavar="PATH",
        help="Export PCAP (protocol capture) to this file path",
    )
    p_convert.add_argument("-v", "--verbose", action="store_true", help="Verbose output")
    p_convert.add_argument("--epat-dir", help="Path to EPAT installation directory")
    p_convert.add_argument(
        "--method",
        choices=["native", "decode"],
        default="native",
        help="Export method: native uses EPAT right-click CSV export, "
             "decode uses our ULF parser (default: native)",
    )

    # --- serve subcommand ---
    p_serve = subparsers.add_parser(
        "serve", help="Start HTTP API server for remote log decoding"
    )
    p_serve.add_argument(
        "--port", type=int, default=8590, help="Port to listen on (default: 8590)"
    )
    p_serve.add_argument("--host", default="0.0.0.0", help="Host to bind (default: 0.0.0.0)")
    p_serve.add_argument("--epat-dir", help="Path to EPAT installation directory")
    p_serve.add_argument(
        "--cleanup-hours", type=float, default=1.0,
        help="Hours to retain completed task results (default: 1)",
    )

    return parser


def cmd_serve(args: argparse.Namespace) -> int:
    """Execute the 'serve' subcommand: start the HTTP API server."""
    epat_dir = _find_epat_dir(args.epat_dir)
    if not epat_dir:
        print(
            "Error: EPAT installation not found. "
            "Use --epat-dir to specify the path.",
            file=sys.stderr,
        )
        return 2

    try:
        import uvicorn
        from .server import create_app
    except ImportError as e:
        print(
            f"Error: serve requires fastapi and uvicorn. "
            f"Install with: pip install epat-log-decoder[server]\n{e}",
            file=sys.stderr,
        )
        return 2

    import logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    )

    print(f"Starting EPAT API server on {args.host}:{args.port}", file=sys.stderr)
    print(f"EPAT directory: {epat_dir}", file=sys.stderr)
    print(f"Swagger docs: http://localhost:{args.port}/docs", file=sys.stderr)

    app = create_app(str(epat_dir), args.cleanup_hours)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    """Main entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "decode":
        return cmd_decode(args)
    elif args.command == "convert":
        return cmd_convert(args)
    elif args.command == "serve":
        return cmd_serve(args)
    return 1


if __name__ == "__main__":
    sys.exit(main())