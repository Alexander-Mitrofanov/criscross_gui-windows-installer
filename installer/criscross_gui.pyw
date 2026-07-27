"""CRISCross Windows GUI — scan a genome FASTA for guide off-targets.

Launched via pythonw.exe (no console window). Requires the CRISCross conda installer layout.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext


def _browse_file(entry: tk.Entry, *, filetypes: list[tuple[str, str]]) -> None:
    path = filedialog.askopenfilename(filetypes=filetypes)
    if path:
        entry.delete(0, tk.END)
        entry.insert(0, path)


def _browse_dir(entry: tk.Entry) -> None:
    path = filedialog.askdirectory()
    if path:
        entry.delete(0, tk.END)
        entry.insert(0, path)


def _browse_save(entry: tk.Entry) -> None:
    path = filedialog.asksaveasfilename(
        defaultextension=".csv",
        filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
    )
    if path:
        entry.delete(0, tk.END)
        entry.insert(0, path)


def _enable_dpi_awareness() -> None:
    """Render crisply on high-DPI Windows displays instead of being bitmap-scaled."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes

        # PROCESS_PER_MONITOR_DPI_AWARE (Windows 8.1+), falling back to system-DPI.
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class CriscrossGui(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("CRISCross — genome off-target scan")
        self.minsize(520, 420)
        self._apply_window_icon()
        self._running = False
        self._proc: subprocess.Popen[str] | None = None
        self._cancel_event = threading.Event()
        self._worker_thread: threading.Thread | None = None

        pad = {"padx": 10, "pady": 6}

        frm = tk.Frame(self)
        frm.pack(fill=tk.X, **pad)

        tk.Label(frm, text="Reference genome (folder containing FASTA):").grid(
            row=0, column=0, sticky="w"
        )
        self.dna_entry = tk.Entry(frm, width=52)
        self.dna_entry.grid(row=0, column=1, sticky="ew", padx=(8, 4))
        tk.Button(frm, text="Browse…", command=lambda: _browse_dir(self.dna_entry)).grid(
            row=0, column=2
        )

        tk.Label(frm, text="Guide RNAs (FASTA):").grid(row=1, column=0, sticky="w")
        self.guides_entry = tk.Entry(frm, width=52)
        self.guides_entry.grid(row=1, column=1, sticky="ew", padx=(8, 4))
        tk.Button(frm, text="Browse…", command=lambda: _browse_file(
            self.guides_entry, filetypes=[("FASTA", "*.fa *.fasta *.fna"), ("All", "*.*")]
        )).grid(row=1, column=2)

        tk.Label(frm, text="Save results (CSV):").grid(row=2, column=0, sticky="w")
        self.out_entry = tk.Entry(frm, width=52)
        self.out_entry.grid(row=2, column=1, sticky="ew", padx=(8, 4))
        tk.Button(frm, text="Browse…", command=lambda: _browse_save(self.out_entry)).grid(
            row=2, column=2
        )

        frm.columnconfigure(1, weight=1)

        opts = tk.Frame(self)
        opts.pack(fill=tk.X, **pad)
        self.score_var = tk.BooleanVar(value=True)
        tk.Checkbutton(
            opts,
            text="Score hits with CRISCross model (slower; adds probability column)",
            variable=self.score_var,
        ).pack(anchor="w")

        tk.Label(
            opts,
            text="Reference genome: select the FOLDER containing your genome FASTA "
            "(cas-offinder requires a directory on Windows, not the file directly).\n"
            "One FASTA or a per-chromosome set is fine; keep guide FASTAs and stray "
            "copies out of that folder.",
            fg="gray",
            justify=tk.LEFT,
        ).pack(anchor="w")

        tk.Label(
            opts,
            text="Guides FASTA: one 23 nt sequence per record (20 nt + PAM, e.g. NGG).",
            fg="gray",
        ).pack(anchor="w")

        btn_row = tk.Frame(self)
        btn_row.pack(fill=tk.X, **pad)
        self.run_btn = tk.Button(btn_row, text="Run scan", command=self._on_run, width=14)
        self.run_btn.pack(side=tk.LEFT)
        self.cancel_btn = tk.Button(
            btn_row, text="Cancel", command=self._on_cancel, width=10, state=tk.DISABLED
        )
        self.cancel_btn.pack(side=tk.LEFT, padx=4)
        tk.Button(btn_row, text="Quit", command=self._on_close, width=10).pack(side=tk.LEFT, padx=8)

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        tk.Label(self, text="Log:").pack(anchor="w", padx=10)
        self.log = scrolledtext.ScrolledText(self, height=14, state=tk.DISABLED, wrap=tk.WORD)
        self.log.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

    def _apply_window_icon(self) -> None:
        """Use the shipped .ico for the title bar and taskbar button."""
        icon = Path(sys.prefix) / "criscross.ico"
        if not icon.is_file():
            icon = Path(__file__).resolve().parent / "criscross.ico"
        if not icon.is_file():
            return
        try:
            self.iconbitmap(default=str(icon))
        except Exception:
            pass

    def _log(self, msg: str) -> None:
        self.log.configure(state=tk.NORMAL)
        self.log.insert(tk.END, msg + "\n")
        self.log.see(tk.END)
        self.log.configure(state=tk.DISABLED)

    def _on_run(self) -> None:
        if self._running:
            return
        dna = self.dna_entry.get().strip()
        guides = self.guides_entry.get().strip()
        out = self.out_entry.get().strip()
        if not dna or not guides or not out:
            messagebox.showwarning("Missing input", "Please choose all three file paths.")
            return
        if not Path(dna).is_dir():
            messagebox.showerror(
                "Invalid folder",
                f"Reference genome folder not found:\n{dna}\n\n"
                "On Windows, cas-offinder expects a folder containing the FASTA "
                "file(s), not the FASTA file itself.",
            )
            return
        if not Path(guides).is_file():
            messagebox.showerror("Invalid file", f"Guides FASTA not found:\n{guides}")
            return
        # Check the genome folder is readable as a genome *before* starting a scan
        # that can run for an hour; otherwise the failure arrives at the very end.
        try:
            from criscross.offinder import genome_fasta_files, unindexed_fasta_like_files

            found = genome_fasta_files(Path(dna))
            stray = unindexed_fasta_like_files(Path(dna))
        except ValueError as exc:
            messagebox.showerror("Invalid genome folder", str(exc))
            return
        except Exception:
            found, stray = [], []
        if stray and not messagebox.askyesno(
            "Unexpected files in genome folder",
            "Cas-OFFinder scans every file in the genome folder that starts with "
            "'>', whatever its extension. These will be scanned but cannot be "
            "indexed, and the run will fail once hits are found:\n\n"
            + "\n".join(f"  • {p.name}" for p in stray[:8])
            + "\n\nRemove them and try again. Continue anyway?",
        ):
            return

        out_path = Path(out)
        if out_path.exists() and not messagebox.askyesno(
            "Overwrite?", f"{out} already exists. Overwrite?"
        ):
            return

        self._running = True
        self._cancel_event.clear()
        self.run_btn.configure(state=tk.DISABLED)
        self.cancel_btn.configure(state=tk.NORMAL)
        if found:
            self._log(f"Genome: {', '.join(p.name for p in found)}")
        self._log("Starting…")
        self._worker_thread = threading.Thread(
            target=self._worker,
            args=(dna, guides, out, self.score_var.get()),
            daemon=True,
        )
        self._worker_thread.start()

    def _on_cancel(self) -> None:
        self._cancel_event.set()
        if self._proc is not None:
            try:
                self._proc.terminate()
            except Exception:
                pass
        # Deliberately leave the button enabled until the run actually ends. The
        # cancel flag is polled by every phase, but a cancel raised before the
        # subprocess exists used to leave the user with no way to stop the run.
        self._log("Cancelling… (stopping at the next checkpoint)")

    def _on_close(self) -> None:
        if self._running:
            if not messagebox.askyesno("Quit", "A scan is running. Stop it and quit?"):
                return
            self._cancel_event.set()
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
            # Wait for the worker to unwind so we do not tear down the
            # interpreter mid-CSV-write and leave a truncated file that looks
            # like a complete result -- but poll via the event loop instead of
            # join(). Blocking the Tk thread would stall the worker's own
            # cross-thread after() calls, which need this loop to drain.
            self._log("Stopping scan before quitting…")
            self._await_worker_then_destroy(deadline=50)
            return
        self.destroy()

    def _await_worker_then_destroy(self, *, deadline: int) -> None:
        thread = self._worker_thread
        if deadline <= 0 or thread is None or not thread.is_alive():
            self.destroy()
            return
        self.after(100, lambda: self._await_worker_then_destroy(deadline=deadline - 1))

    def _on_proc_started(self, proc: subprocess.Popen[str] | None) -> None:
        self._proc = proc

    def _safe_after(self, func) -> None:
        """Schedule on the Tk thread, tolerating a window that is already gone."""
        try:
            self.after(0, func)
        except (RuntimeError, tk.TclError):
            pass

    def _worker(self, dna: str, guides: str, out: str, score: bool) -> None:
        # Imported before the try block: binding it inside would leave the
        # `except ScanCancelled` clause referencing an unbound name if the import
        # itself failed, turning a clear import error into an UnboundLocalError.
        try:
            from criscross.offinder import ScanCancelled, find_all_offtargets
        except Exception as exc:
            message = f"Could not load criscross: {exc}"
            self._log_thread(f"ERROR: {message}\n{traceback.format_exc()}")
            self._safe_after(lambda: messagebox.showerror("Error", message))
            self._safe_after(self._run_done)
            return

        try:
            self._log_thread("Running Cas-OFFinder (this may take a while)…")
            hits = find_all_offtargets(
                fasta=dna,
                guides_fasta=guides,
                output_csv=out,
                score=score,
                verbose=False,
                line_callback=self._log_thread,
                on_proc_started=self._on_proc_started,
                should_cancel=self._cancel_event.is_set,
            )
            n = len(hits)
            self._log_thread(f"Done. {n} hit(s) written to {out}")
            self._safe_after(
                lambda: messagebox.showinfo("Finished", f"Saved {n} rows to\n{out}")
            )
        except ScanCancelled as exc:
            # Bind the message now: Python deletes the `except ... as` name when the
            # handler exits, so a lambda closing over `exc` would raise NameError
            # by the time Tk runs it -- and under pythonw.exe that error is invisible.
            detail = str(exc)
            self._log_thread(f"Scan cancelled. {detail} No results were saved.")
            self._safe_after(
                lambda: messagebox.showinfo(
                    "Cancelled", f"Scan was cancelled.\n\n{detail}\n\nNo results were saved."
                )
            )
        except Exception as exc:
            message = str(exc) or exc.__class__.__name__
            tb = traceback.format_exc()
            self._log_thread(f"ERROR: {message}\n{tb}")
            self._safe_after(lambda: messagebox.showerror("Error", message))
        finally:
            self._proc = None
            self._safe_after(self._run_done)

    def _log_thread(self, msg: str) -> None:
        try:
            self.after(0, lambda: self._log(msg))
        except (RuntimeError, tk.TclError):
            pass

    def _run_done(self) -> None:
        self._running = False
        self.run_btn.configure(state=tk.NORMAL)
        self.cancel_btn.configure(state=tk.DISABLED)


def main() -> None:
    _enable_dpi_awareness()
    app = CriscrossGui()
    app.mainloop()


if __name__ == "__main__":
    main()
