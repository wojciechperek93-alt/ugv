# M3 — percepcja i autonomia (przed testami fizycznymi)

## Rozróżnienie symulacja / real
- **Symulacja:** `use_sim_time=true`, misje i Nav2 testowane bez sprzętu;
  logika misji testowana na hoście (`tests/test_mission_logic.py`).
- **Real:** `use_sim_time=false`, etap fizyczny wymaga RC w ręku operatora
  i bramki ESP32 (arm/AUTO/stop). Autonomia bez RC to osobna decyzja po
  ocenie ryzyka — nie jest włączona.

## Czujniki (parametry: `ugv_bringup/config/sensors.yaml`)
| Czujnik | Model | Status | Temat |
|---|---|---|---|
| LiDAR 2D | STL-27L kandydat | TBD model/interfejs | `/scan` |
| IMU | MPU6050 | interfejs TBD | `/imu/data` |
| GPS | NEO-M8N | port TBD | `/gps/fix` |
| Kamera IP | Tapo C530WS kandydat | TBD, sekrety poza repo | `/camera/image_raw` |
| Radar mmWave | posiadany | model TBD | `/radar/targets` |
| Termiczny | AMG8833 8×8 | pomocniczy | `/thermal/image` |

Launch `sensors.launch.py` świadomie nie uruchamia fikcyjnych sterowników;
sterownik dodajemy po potwierdzeniu modelu.

## Detekcja zdarzeń (`ugv_perception`)
Interfejs YOLO: obraz → zdarzenia `osoba/pojazd/zwierze` na `/ugv/events`.
Bez modelu/wag status `unavailable`, zero udawanych detekcji. Wyłącznie
alarm dla operatora — bez uzbrojenia i konfrontacji fizycznej.

## SLAM + Nav2 (`ugv_navigation`)
SLAM Toolbox (mapowanie, potem lokalizacja), Nav2: costmapy lokalna/globalna
z `/scan`, planner NavFn, controller Regulated Pure Pursuit, velocity
smoother bez ruchu bocznego (skid-steer), patrol ≤1,5 m/s.

## Misje patrolowe (`ugv_missions`)
Waypointy z `config/mission.yaml`, komendy operatora `/ugv/mission_cmd`
(start/pause/resume/stop), status `/ugv/mission_status`, log zdarzeń.
Utrata łączności i przeszkoda pauzują misję; **brak samoczynnego
wznowienia** — resume tylko jawną komendą operatora, po awarii restart.

## Uruchomienie (SBC z ROS 2; tu NIEWYKONANO — brak ROS 2)
```bash
cd ros2_ws && colcon build --symlink-install && source install/setup.bash
ros2 launch ugv_bringup ugv.launch.py
ros2 launch ugv_navigation navigation.launch.py
ros2 launch ugv_missions missions.launch.py
ros2 launch ugv_perception detection.launch.py
ros2 topic pub /ugv/mission_cmd std_msgs/String "data: start"
```
