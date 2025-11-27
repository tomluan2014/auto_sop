import subprocess
import sys
import os
from pathlib import Path
import argparse

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)

DEFAULT_LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or "gemini").lower()
PYTHON_EXE = sys.executable


def build_env(llm_provider: str | None = None, extra_env: dict | None = None) -> dict:
    env = os.environ.copy()
    if llm_provider:
        env["LLM_PROVIDER"] = llm_provider
    if extra_env:
        env.update(extra_env)
    return env


def run_cmd(desc: str, script_name: str, llm_provider: str | None = None, extra_env: dict | None = None):
    print("\n" + "=" * 60)
    print(f"[RUN] {desc}")
    print(f"[SCRIPT] {script_name}")
    if llm_provider:
        print(f"[LLM] {llm_provider}")
    print("=" * 60 + "\n")

    env = build_env(llm_provider, extra_env)

    try:
        subprocess.run([PYTHON_EXE, script_name], check=True, env=env)
        print(f"\n[DONE] {desc}\n")
    except subprocess.CalledProcessError as e:
        print(f"\n[FAILED] {script_name} exit code: {e.returncode}\n")
    except KeyboardInterrupt:
        print(f"\n[INTERRUPTED] {desc}\n")


# ---------- manual branch ----------

def manual_record_only(llm_provider: str | None = None):
    """Only run manual recorder (recorder_sop.py)."""
    run_cmd("Manual record", "recorder_sop.py", llm_provider)


def manual_full_pipeline(llm_provider: str):
    """Manual: record -> generate doc."""
    print("\nManual flow: record -> generate doc\n")
    input("Press Enter to start manual recording (Ctrl+C to stop recording)...")

    manual_record_only(llm_provider)
    run_cmd("Generate MOP doc (manual)", "extract_context_for_ai.py", llm_provider)

    print("\nManual flow finished.\n")


# ---------- auto branch ----------

def auto_record_only(use_clip: bool = True, llm_provider: str | None = None):
    """Only run auto recorder."""
    env = {"AUTO_RECORDER_USE_CLIP": "1" if use_clip else "0"}
    desc = f"Auto record (crop={'on' if use_clip else 'off'})"
    run_cmd(desc, "auto_recorder.py", llm_provider, extra_env=env)


def postprocess_only(llm_provider: str | None = None):
    """Only run postprocess_actions."""
    run_cmd("Postprocess actions", "postprocess_actions.py", llm_provider)


def auto_generate_doc_only(llm_provider: str):
    """Only generate doc for auto flow."""
    run_cmd("Generate MOP doc (auto)", "auto_extract_context_for_ai.py", llm_provider)


def run_full_auto_pipeline(use_clip: bool = True, llm_provider: str = DEFAULT_LLM_PROVIDER):
    """Auto: record -> postprocess -> generate doc."""
    print("\nAuto flow: record -> postprocess -> generate doc")
    print(f"  element crop: {'on' if use_clip else 'off'}")
    print(f"  LLM: {llm_provider}\n")
    input("Press Enter to start auto recording (Ctrl+C to stop recording)...")

    auto_record_only(use_clip=use_clip, llm_provider=llm_provider)
    postprocess_only(llm_provider)
    auto_generate_doc_only(llm_provider)

    print("\nAuto flow finished.\n")


# ---------- interactive menu ----------

def print_menu(current_llm: str):
    print("\n" + "=" * 60)
    print("MOP/SOP Recorder & Generator")
    print("=" * 60)
    print("cwd:", BASE_DIR)
    print(f"LLM: {current_llm} (gemini / aliqw)")
    print("\nSelect an action:")
    print("  1) Manual record only")
    print("  2) Manual full flow (record -> extract_context_for_ai)")
    print("  3) Auto record only (crop on)")
    print("  4) Postprocess only")
    print("  5) Auto doc only (auto_extract_context_for_ai)")
    print("  6) Auto full flow (crop on)")
    print("  7) Auto full flow (crop off)")
    print("  L) Switch LLM (gemini / aliqw)")
    print("  0) Exit")
    print("=" * 60)


def interactive_menu(default_llm: str):
    llm_provider = default_llm
    while True:
        print_menu(llm_provider)
        choice = input("Enter choice: ").strip()

        if choice == "1":
            manual_record_only(llm_provider)
        elif choice == "2":
            manual_full_pipeline(llm_provider)
        elif choice == "3":
            auto_record_only(use_clip=True, llm_provider=llm_provider)
        elif choice == "4":
            postprocess_only(llm_provider)
        elif choice == "5":
            auto_generate_doc_only(llm_provider)
        elif choice == "6":
            run_full_auto_pipeline(use_clip=True, llm_provider=llm_provider)
        elif choice == "7":
            run_full_auto_pipeline(use_clip=False, llm_provider=llm_provider)
        elif choice.lower() == "l":
            new_llm = input("Enter LLM (gemini / aliqw): ").strip().lower()
            if new_llm in {"gemini", "aliqw"}:
                llm_provider = new_llm
            else:
                print("Invalid LLM. Use gemini or aliqw.\n")
        elif choice == "0":
            print("Goodbye!\n")
            break
        else:
            print("Invalid option. Try again.\n")


# ---------- args ----------

def parse_args():
    parser = argparse.ArgumentParser(
        description="MOP/SOP recorder & generator (supports Gemini and AliQW/DashScope)",
        epilog=(
            "Examples:\n"
            "  python mop_cli.py                        # interactive menu\n"
            "  python mop_cli.py manual                 # manual: record -> extract_context_for_ai\n"
            "  python mop_cli.py auto                   # auto: record -> postprocess -> auto_extract_context_for_ai\n"
            "  python mop_cli.py auto --no-clip         # auto: disable element crop (full viewport)\n"
            "  python mop_cli.py auto --llm aliqw       # auto: use AliQW/DashScope model\n"
            "  GEMINI_API_KEY=xxx python mop_cli.py auto --llm gemini\n"
            "  ALI_QW_API_KEY=xxx python mop_cli.py manual --llm aliqw\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "mode",
        nargs="?",
        choices=["manual", "auto"],
        help="manual or auto; omit to open interactive menu",
    )

    parser.add_argument(
        "--no-clip",
        action="store_true",
        help="auto mode: disable element crop (use full viewport)",
    )

    parser.add_argument(
        "--llm",
        choices=["gemini", "aliqw"],
        default=None,
        help="LLM provider: gemini (Google) or aliqw (QianWen/DashScope)",
    )

    return parser.parse_args()


def main():
    args = parse_args()
    selected_llm = (args.llm or DEFAULT_LLM_PROVIDER).lower()

    if not args.mode:
        interactive_menu(selected_llm)
        return

    if args.mode == "manual":
        manual_full_pipeline(selected_llm)
    elif args.mode == "auto":
        use_clip = not args.no_clip
        run_full_auto_pipeline(use_clip=use_clip, llm_provider=selected_llm)
    else:
        interactive_menu(selected_llm)


if __name__ == "__main__":
    main()
