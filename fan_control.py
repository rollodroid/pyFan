#!/root/fan_control_venv/bin/python3
from datetime import datetime
import glob
import os
import subprocess
import time
import sys
import requests
import threading
from pySMART import Device

# Globale Variablen
ENABLE_LOGGING = False
ENABLE_CONSOLE_OUTPUT = False
HA_URL = "http://homeassistant:8123"
HA_TOKEN = "ey_deintoken"
int_val = 10000
HDD_I = 5
HDD_P = 2000
index = 0
values = [0] * 10
CPU_H = 1900
CPU_I = 2
CPU_P = 50
CPUIndex = 0
CPUTempArray = [80] * 10
CPUTempAvg = 800  # Initialwert in 0.1 °C (80 °C)
CPUTempRefDisplay = 65.0  # Initialwert in °C
status = "OK"
last_ha_send = time.time() + 10  # Erster Update nach 10 Sekunden
fan1_rpm_old = 0
fan3_rpm_old = 0
fan4_rpm_old = 0

# HWMON-Pfad dynamisch ermitteln
HWMON_PATH = None
for hwmon_dir in glob.glob("/sys/class/hwmon/hwmon*/"):
    try:
        with open(f"{hwmon_dir}name", "r") as f:
            if f.read().strip() == "nct6798":
                HWMON_PATH = hwmon_dir
                break
    except:
        pass
if HWMON_PATH is None:
    status = "Error"

# Funktion zum Senden an Home Assistant
def send_state(entity, value, unit, friendly_name, icon, unique_id):
    headers = {
        "Authorization": f"Bearer {HA_TOKEN}",
        "Content-Type": "application/json"
    }
    data = {
        "state": str(value),
        "attributes": {
            "unit_of_measurement": unit,
            "friendly_name": friendly_name,
            "icon": icon,
            "unique_id": unique_id,
            "device_info": {
                "identifiers": [("pve_2", "pve_2")],
                "name": "PVE_2",
                "manufacturer": "ASUS",
                "model": "TUF Gaming B550"
            }
        },
        "force_update": True
    }
    try:
        response = requests.post(f"{HA_URL}/api/states/{entity}", json=data, headers=headers)
        response.raise_for_status()
    except requests.RequestException:
        pass

# PWM-Register aktivieren
if HWMON_PATH:
    try:
        if os.path.exists(f"{HWMON_PATH}pwm1_enable"):
            with open(f"{HWMON_PATH}pwm1_enable", "w") as f:
                f.write("1")
        if os.path.exists(f"{HWMON_PATH}pwm3_enable"):
            with open(f"{HWMON_PATH}pwm3_enable", "w") as f:
                f.write("1")
        if os.path.exists(f"{HWMON_PATH}pwm4_enable"):
            with open(f"{HWMON_PATH}pwm4_enable", "w") as f:
                f.write("1")
    except (PermissionError, OSError):
        status = "Error"

# CPU-Temperaturpfade
CPUTemps = glob.glob("/sys/class/hwmon/hwmon*/temp1_input")

# Regelungs-Thread (2 Sekunden)
def control_loop():
    global int_val, index, values, CPU_H, CPUIndex, CPUTempArray, CPUTempAvg, CPUTempRefDisplay, status
    while True:
        try:
            status = "OK"  # Setze zu Beginn auf OK
            # HDD-Temperaturregelung
            HddTemperatureDiffMax = -100
            disks = [line.split()[0] for line in subprocess.check_output("lsblk -d -o NAME,TRAN | grep 'sata' | awk '{print \"/dev/\"$1}'", shell=True).decode().splitlines() if line]

            for disk in disks:
                if os.path.exists(disk):
                    try:
                        dev = Device(disk)
                        HddTemperatureCurrent = dev.temperature if dev.temperature is not None else 0
                        HddCompleteString = dev.model if dev.model is not None else "Generisch"
                        HddTemperatureReference = 45
                        if "WD101EMAZ" in HddCompleteString:
                            HddTemperatureReference = 55
                        elif "ST2000DM001-9YN1" in HddCompleteString:
                            HddTemperatureReference = 50
                        elif "WD60EFRX-68MYMN1" in HddCompleteString:
                            HddTemperatureReference = 50
                        elif "WD120EDAZ-11F3RA0" in HddCompleteString:
                            HddTemperatureReference = 55
                        if HddTemperatureCurrent > 0:
                            HddTemperatureDiff = HddTemperatureCurrent - HddTemperatureReference
                            if HddTemperatureDiff > HddTemperatureDiffMax:
                                HddTemperatureDiffMax = HddTemperatureDiff
                    except Exception:
                        status = "Error"

            # Limit HDD-Temperaturdifferenz
            HddTemperatureDiffMax = max(min(HddTemperatureDiffMax, 5), -5)
            values[index] = HddTemperatureDiffMax
            index = (index + 1) % 10
            maxavg = sum(values)
            int_val += maxavg
            int_val = max(int_val, 0)
            if HDD_I * int_val + HDD_P * HddTemperatureDiffMax < 0:
                int_val = -HDD_P * HddTemperatureDiffMax // HDD_I
            if HDD_I * int_val + HDD_P * HddTemperatureDiffMax > 205000:
                int_val = (205000 - HDD_P * HddTemperatureDiffMax) // HDD_I
            pwm = (HDD_I * int_val + HDD_P * HddTemperatureDiffMax) // 1000
            if pwm > 0:
                pwm += 30
            if HWMON_PATH:
                try:
                    if os.path.exists(f"{HWMON_PATH}pwm3"):
                        with open(f"{HWMON_PATH}pwm3", "w") as f:
                            f.write(str(pwm))
                    if os.path.exists(f"{HWMON_PATH}pwm4"):
                        with open(f"{HWMON_PATH}pwm4", "w") as f:
                            f.write(str(pwm))
                except (PermissionError, OSError):
                    status = "Error"

            # CPU-Temperaturregelung
            CPUTemp = 0
            for t in CPUTemps:
                try:
                    temp = int(open(t, "r").read().strip()) / 1000
                    if temp > CPUTemp:
                        CPUTemp = temp
                except:
                    pass
            CPUTempArray[CPUIndex] = CPUTemp
            CPUIndex = (CPUIndex + 1) % 10
            CPUTempAvg = sum(CPUTempArray)
            CPUTempAvgDisplay = CPUTempAvg / 10
            CPUTempRef = 650
            CPUTempRefDisplay = CPUTempRef / 10
            CPU_diff = CPUTempAvg - CPUTempRef
            CPU_H += CPU_P * CPU_diff + CPU_I * CPU_diff
            if CPU_H < 0:
                CPU_H = 0
            if CPU_H > 25500:
                CPU_H = 25500
            if CPU_diff > 100:
                CPU_H = 25500
            if CPU_diff < -100:
                CPU_H = 1900
            CPU_pwm = int(CPU_H // 100)
            if HWMON_PATH:
                try:
                    if os.path.exists(f"{HWMON_PATH}pwm1"):
                        with open(f"{HWMON_PATH}pwm1", "w") as f:
                            f.write(str(CPU_pwm))
                except (PermissionError, OSError):
                    status = "Error"

            time.sleep(2)
        except Exception:
            status = "Error"
            time.sleep(2)

# HA-Update-Thread (10 Sekunden)
def ha_update_loop():
    global CPUTempAvg, CPUTempRefDisplay, status, last_ha_send, fan1_rpm_old, fan3_rpm_old, fan4_rpm_old
    while True:
        try:
            if time.time() >= last_ha_send:
                disks = [line.split()[0] for line in subprocess.check_output("lsblk -d -o NAME,TRAN | grep 'sata' | awk '{print \"/dev/\"$1}'", shell=True).decode().splitlines() if line]
                for disk in disks:
                    if os.path.exists(disk):
                        try:
                            dev = Device(disk)
                            HddTemperatureCurrent = dev.temperature if dev.temperature is not None else 0
                            HddCompleteString = dev.model if dev.model is not None else "Generisch"
                            HddTemperatureReference = 45
                            if "WD101EMAZ" in HddCompleteString:
                                HddTemperatureReference = 55
                            elif "ST2000DM001-9YN1" in HddCompleteString:
                                HddTemperatureReference = 50
                            elif "WD60EFRX-68MYMN1" in HddCompleteString:
                                HddTemperatureReference = 50
                            elif "WD120EDAZ-11F3RA0" in HddCompleteString:
                                HddTemperatureReference = 55
                            disk_name = disk.replace("/dev/", "")
                            send_state(
                                f"sensor.pve_2_{disk_name}_temp",
                                HddTemperatureCurrent,
                                "°C",
                                f"PVE_2 {disk_name} Temperatur",
                                "mdi:thermometer",
                                f"pve_2_{disk_name}_temp"
                            )
                            send_state(
                                f"sensor.pve_2_{disk_name}_target_temp",
                                HddTemperatureReference,
                                "°C",
                                f"PVE_2 {disk_name} Soll-Temperatur",
                                "mdi:thermometer",
                                f"pve_2_{disk_name}_target_temp"
                            )
                            health = subprocess.check_output(f"smartctl -H {disk} | grep 'SMART overall-health self-assessment test result' | awk '{{print $6}}'", shell=True).decode().strip()
                            if health:
                                send_state(
                                    f"sensor.pve_2_{disk_name}_health",
                                    health,
                                    "",
                                    f"PVE_2 {disk_name} Zustand",
                                    "mdi:alert-circle",
                                    f"pve_2_{disk_name}_health"
                                )
                        except Exception:
                            pass
                send_state(
                    "sensor.pve_2_cpu_temp",
                    f"{CPUTempAvg / 10:.1f}",
                    "°C",
                    "PVE_2 CPU Temperatur",
                    "mdi:thermometer",
                    "pve_2_cpu_temp"
                )
                send_state(
                    "sensor.pve_2_cpu_target_temp",
                    f"{CPUTempRefDisplay:.1f}",
                    "°C",
                    "PVE_2 CPU Soll-Temperatur",
                    "mdi:thermometer",
                    "pve_2_cpu_target_temp"
                )
                if HWMON_PATH:
                    try:
                        with open(f"{HWMON_PATH}pwm1", "r") as f:
                            pwm1_value = int(f.read().strip())
                        send_state(
                            "sensor.pve_2_pwm1",
                            pwm1_value,
                            "",
                            "PVE_2 CPU PWM",
                            "mdi:fan",
                            "pve_2_pwm1"
                        )
                    except:
                        pass
                    try:
                        with open(f"{HWMON_PATH}pwm3", "r") as f:
                            pwm3_value = int(f.read().strip())
                        send_state(
                            "sensor.pve_2_pwm3",
                            pwm3_value,
                            "",
                            "PVE_2 HDD PWM3",
                            "mdi:fan",
                            "pve_2_pwm3"
                        )
                    except:
                        pass
                    try:
                        with open(f"{HWMON_PATH}pwm4", "r") as f:
                            pwm4_value = int(f.read().strip())
                        send_state(
                            "sensor.pve_2_pwm4",
                            pwm4_value,
                            "",
                            "PVE_2 HDD PWM4",
                            "mdi:fan",
                            "pve_2_pwm4"
                        )
                    except:
                        pass
                    try:
                        with open(f"{HWMON_PATH}fan1_input", "r") as f:
                            fan1_rpm = int(f.read().strip())
                            if fan1_rpm > 5000:
                                fan1_rpm = fan1_rpm_old
                            else:
                                fan1_rpm_old = fan1_rpm
                        send_state(
                            "sensor.pve_2_fan1_rpm",
                            fan1_rpm,
                            "RPM",
                            "PVE_2 CPU Lüfterdrehzahl",
                            "mdi:fan",
                            "pve_2_fan1_rpm"
                        )
                    except:
                        pass
                    try:
                        with open(f"{HWMON_PATH}fan3_input", "r") as f:
                            fan3_rpm = int(f.read().strip())
                            if fan3_rpm > 5000:
                                fan3_rpm = fan3_rpm_old
                            else:
                                fan3_rpm_old = fan3_rpm
                        send_state(
                            "sensor.pve_2_fan3_rpm",
                            fan3_rpm,
                            "RPM",
                            "PVE_2 HDD Lüfterdrehzahl 3",
                            "mdi:fan",
                            "pve_2_fan3_rpm"
                        )
                    except:
                        pass
                    try:
                        with open(f"{HWMON_PATH}fan4_input", "r") as f:
                            fan4_rpm = int(f.read().strip())
                            if fan4_rpm > 5000:
                                fan4_rpm = fan4_rpm_old
                            else:
                                fan4_rpm_old = fan4_rpm
                        send_state(
                            "sensor.pve_2_fan4_rpm",
                            fan4_rpm,
                            "RPM",
                            "PVE_2 HDD Lüfterdrehzahl 4",
                            "mdi:fan",
                            "pve_2_fan4_rpm"
                        )
                    except:
                        pass
                send_state(
                    "sensor.pve_2_status",
                    status,
                    "",
                    "PVE_2 Status",
                    "mdi:server",
                    "pve_2_status"
                )
                status = "Error"  # Setze auf Error nach Senden
                last_ha_send += 10  # Erhöhe um 10 Sekunden
            time.sleep(1)  # Prüfe jede Sekunde
        except Exception:
            status = "Error"
            time.sleep(1)

# Threads starten
control_thread = threading.Thread(target=control_loop, daemon=True)
ha_update_thread = threading.Thread(target=ha_update_loop, daemon=True)
control_thread.start()
ha_update_thread.start()

# Hauptthread: Threads am Leben halten
try:
    while True:
        time.sleep(10)
except KeyboardInterrupt:
    sys.exit(0)