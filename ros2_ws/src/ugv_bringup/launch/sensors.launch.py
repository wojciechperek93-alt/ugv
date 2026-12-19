"""Launch czujników M3.

Świadomie NIE uruchamia fikcyjnych sterowników: każdy czujnik wymaga
potwierdzonego modelu/interfejsu (config/sensors.yaml, TBD). Po wyborze
modelu dodaj tu Node właściwego sterownika z parametrami z YAML.
"""
from launch import LaunchDescription
from launch.actions import LogInfo

def generate_launch_description():
    return LaunchDescription([
        LogInfo(msg="Czujniki: wszystkie wyłączone do potwierdzenia modeli "
                    "(ugv_bringup/config/sensors.yaml). Brak udawanych sterowników."),
    ])
