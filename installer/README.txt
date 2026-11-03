Wind Turbine SCADA HMI
======================

This application reads two Schneider TM221 PLCs over the network (Modbus TCP)
and shows the wind-turbine process, alarms and diagnostics. No Python needs to
be installed to run it.


FIRST-TIME SETUP  (do this once, before launching)
--------------------------------------------------
1. Set the PLC IP addresses:
     Start Menu  >  "Edit PLC Settings (settings.ini)"
     (or right-click settings.ini in the install folder > Open with Notepad)

2. In settings.ini, set your two PLC addresses and save:

     [plc]
     plc1_host = 12.8.201.11      <-- change to your PLC1 IP
     plc2_host = 12.8.201.12      <-- change to your PLC2 IP
     plc1_port = 502
     plc2_port = 502

   If settings.ini is missing, the app uses built-in defaults and still runs.

3. Make sure this PC is on the SAME network as the PLCs
   (for example an IP in 12.8.201.x with mask 255.255.255.0).


RUNNING
-------
Launch "Wind Turbine SCADA" from the Start Menu or the desktop shortcut.
The two link indicators at the top turn green when each PLC is connected.


NOTES
-----
- Editing settings.ini may ask for Administrator permission (the app is
  installed in Program Files). If Notepad cannot save, right-click Notepad,
  choose "Run as administrator", then open the file from there.
- If a PLC indicator stays red while the PC can ping the PLC, check that
  Windows Firewall / antivirus is not blocking outbound TCP port 502.
- Changing the PLC IPs later only means editing settings.ini again - no
  reinstall is needed.
