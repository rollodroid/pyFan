# Fan-Control-Skript für Proxmox mit Home Assistant-Integration

## Einführung

Dieses Python-Skript steuert die Lüftergeschwindigkeit (PWM) für Festplatten (HDDs) und CPU auf einem Proxmox-Host basierend auf Temperaturwerten. Es regelt die Lüfter alle 2 Sekunden, sendet Daten (Temperaturen, PWM-Werte, Lüfterdrehzahlen, SMART-Zustand) alle 10 Sekunden an Home Assistant (HA) und sorgt für stabile Lüfterregelung. Es verwendet `pySMART` für SMART-Daten, `requests` für HA und ist robust mit Threads und Plausibilitätsprüfungen (z. B. Drehzahlen > 5.000 RPM werden korrigiert).

**Hardware-Voraussetzungen**:
- ASUS TUF Gaming B550-Mainboard (oder ähnlich mit Nuvoton NCT6798D-Chip).
- Proxmox VE (getestet mit Kernel 6.14.11-3-pve).
- SATA-HDDs (z. B. WD, ST-Modelle).
- Lüfter an `pwm1` (CPU), `pwm3`, `pwm4` (HDDs).

**Software-Voraussetzungen**:
- Python 3.8+.
- `smartmontools` für SMART-Daten.
- Home Assistant für Updates (URL: `http://homeassistant:8123`, Token erforderlich).

## Einrichtung

### Schritt 1: Abhängigkeiten installieren

Es sollte unbedingt geprüft werden ob, die Lüfterregelung korrekt funktioniert (auch nach Reboot) und evtl. ein automatisches Runterfahren des Systems bei Überhitzung noch selbst umgesetzt werden. Ich kann keine Haftung für Schäden übernehmen.

Führe die folgenden Befehle als root aus:

```bash
apt update
apt install python3 python3-pip python3-venv smartmontools -y
```

### Schritt 2: Virtual Environment (venv) einrichten

Erstelle eine venv, um Abhängigkeiten zu isolieren:

```bash
python3 -m venv /root/fan_control_venv
source /root/fan_control_venv/bin/activate
pip install requests pySMART
deactivate
```

### Schritt 3: Skript herunterladen und konfigurieren

1. Lade das Skript herunter (z. B. von GitHub) und speichere es als `/root/fan_control.py`.

2. Passe die Konfiguration an:
   - `HA_URL = "http://homeassistant:8123"` (deine HA-URL).
   - `HA_TOKEN = "dein_token"` (Long-Lived Access Token aus HA: Profil > Long-Lived Access Tokens).
   - `HWMON_PATH`: Wird dynamisch ermittelt, aber überprüfe mit `ls /sys/class/hwmon/`.

### Schritt 4: Treiber laden

Der `nct6798`-Treiber für PWM-Steuerung muss geladen werden:

```bash
modprobe nct6798
```

Für Reboot-Resistenz:
```bash
echo "nct6798" >> /etc/modules
update-initramfs -u
```

### Schritt 5: Skript als Systemd-Dienst einrichten

Erstelle einen Dienst für automatischen Start:

```bash
echo "" > /etc/systemd/system/fan_control.service
nano /etc/systemd/system/fan_control.service
```

Füge ein:
```
[Unit]
Description=Temperaturregelung für Festplatten und CPU
After=local-fs.target sysinit.target

[Service]
Type=simple
ExecStart=/root/fan_control_venv/bin/python3 /root/fan_control.py
Restart=always
User=root

[Install]
WantedBy=multi-user.target
```

Aktiviere:
```bash
systemctl daemon-reload
systemctl enable fan_control
systemctl start fan_control
systemctl status fan_control
```

### Schritt 6: Home Assistant-Integration

Das Skript sendet Sensoren an HA:
- `sensor.pve_2_sda_temp` (HDD-Temp).
- `sensor.pve_2_cpu_temp` (CPU-Temp).
- `sensor.pve_2_pwm1` (PWM-Werte).
- `sensor.pve_2_fan1_rpm` (Lüfterdrehzahlen).
- `sensor.pve_2_status` („OK“ oder „Error“).

In HA:
- Erstelle Automatisierungen für Alarme (z. B. bei CPU >75 °C).
- Beispiel YAML:
  ```
  automation:
    - alias: CPU Temp Alarm
      trigger:
        - platform: numeric_state
          entity_id: sensor.pve_2_cpu_temp
          above: 75
      action:
        - service: notify.mobile_app
          data:
            message: "PVE2 CPU Temperatur über 75 °C!"
  ```

### Schritt 7: Debugging

Falls Probleme auftreten:
- Aktiviere Logging: Setze `ENABLE_LOGGING = True` im Skript.
- Prüfe Logs:
  ```bash
  tail -f /var/log/fan_control.log
  ```
- Prüfe Treiber:
  ```bash
  lsmod | grep nct6798
  sensors | grep -E 'fan|pwm'
  ```
- Prüfe HA-Sensoren:
  ```bash
  curl -k -X GET http://homeassistant:8123/api/states -H "Authorization: Bearer {HA_TOKEN}" | grep pv
  ```
