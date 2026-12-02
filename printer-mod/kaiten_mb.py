# Starts kaiten the same way /usr/apps/kaiten does, plus the add-ons: color-change
# pauses and live Z adjust.
# Run on the printer by mbmod.sh: python -S /home/mbmod/kaiten_mb.py
import sys
import faulthandler

faulthandler.enable()
import crazyimporthack            # MakerBot's loader for kaiten's bundled code
sys.path.insert(0, '/home/mbmod')
import mbpause                    # color-change pauses (see mbpause.py)
import mbzlive                    # live Z adjust during prints (see mbzlive.py)
import kaiten.main

code = kaiten.main.main()
sys.exit(code if isinstance(code, int) else 0)
