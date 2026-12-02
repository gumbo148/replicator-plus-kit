#!/bin/sh
# Runs ON THE PRINTER (/home/mbmod/mbmod.sh). Switches the printer software between
# stock kaiten and kaiten with the color-change pause add-on.
#   mbmod.sh on       restart with the add-on
#   mbmod.sh off      restart stock (a reboot also always comes back stock)
#   mbmod.sh status   print "on" or "off"
# Progress goes to /tmp/mbmod.log, ending with a DONE or FAILED line.
L=/tmp/mbmod.log
LOG=/home/logs/kaiten/kaiten.log
PID=/tmp/kaiten.pid

is_on() { ps | grep -q "[k]aiten_mb.py"; }

case "$1" in
  status) if is_on; then echo on; else echo off; fi; exit 0 ;;
  on|off) ;;
  *) echo "usage: $0 on|off|status"; exit 1 ;;
esac

echo "start $1 $(date)" > $L
MARK=$(wc -l < $LOG)
/etc/init.d/S07BotUI stop >> $L 2>&1
# Stop whichever kaiten is running (stock or add-on); both use the same pid file.
start-stop-daemon -K -p $PID >> $L 2>&1
i=0; while ps | grep -qE "[/]usr/apps/kaiten|[k]aiten_mb.py|[p]rinterpanel -qws"; do
  i=$((i+1)); [ $i -gt 60 ] && break; sleep 1; done
echo "stopped after ${i}s" >> $L

if [ "$1" = on ]; then
  echo "Starting Kaiten with color-change add-on" >> $L
  ulimit -c unlimited
  PYTHONHASHSEED=0 start-stop-daemon -S -m -b -p $PID -x /usr/bin/python -- -S /home/mbmod/kaiten_mb.py >> $L 2>&1
else
  /etc/init.d/S05Kaiten start >> $L 2>&1
fi

ok=0; i=0; while [ $i -lt 240 ]; do
  if [ -S /tmp/kaiten.socket ] && tail -n +$MARK $LOG | grep -q "libmachine initialized"; then ok=1; break; fi
  if ! ps | grep -qE "[/]usr/apps/kaiten|[k]aiten_mb.py"; then break; fi
  i=$((i+2)); sleep 2; done
echo "kaiten ready=$ok after ${i}s" >> $L

if [ $ok = 0 ] && [ "$1" = on ]; then
  echo "add-on start failed, falling back to stock" >> $L
  start-stop-daemon -K -p $PID >> $L 2>&1; sleep 2
  /etc/init.d/S05Kaiten start >> $L 2>&1
  i=0; while [ $i -lt 240 ]; do
    [ -S /tmp/kaiten.socket ] && tail -n +$MARK $LOG | grep -q "libmachine initialized" && break
    i=$((i+2)); sleep 2; done
  /etc/init.d/S07BotUI start >> $L 2>&1
  echo "FAILED $(date)" >> $L; exit 1
fi
/etc/init.d/S07BotUI start >> $L 2>&1
echo "DONE $1 $(date)" >> $L
