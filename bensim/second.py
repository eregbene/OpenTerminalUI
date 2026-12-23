"""Second-account entry point: `python -m bensim.second bridge|live`. Same code as bensim.mt5_bridge / bensim.live, but a
command line the main watchdog + autostart do not match (they look for '*bensim.mt5_bridge*' / '*python -m bensim.live*'
and would otherwise adopt or kill this account's processes). Account settings come from env (bensim/start_risen.ps1)."""
import runpy
import sys

mod = {"bridge": "bensim.mt5_bridge", "live": "bensim.live"}[sys.argv.pop(1)]  # the rest of argv goes to the module
runpy.run_module(mod, run_name="__main__", alter_sys=True)
