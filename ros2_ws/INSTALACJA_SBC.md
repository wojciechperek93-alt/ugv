# Instalacja ROS 2 na komputerze pokładowym (SBC, Linux)

Bez hardkodowania modelu komputera (kandydat: RK3588; dowolny SBC
z Ubuntu 22.04/24.04 arm64/amd64).

## 1. ROS 2
Ubuntu 22.04 -> ROS 2 Humble; 24.04 -> Jazzy. Instalacja wg
docs.ros.org (ros-base + narzędzia). Pakiety systemowe:

    sudo apt install ros-$ROS_DISTRO-robot-state-publisher \
      ros-$ROS_DISTRO-robot-localization ros-$ROS_DISTRO-xacro \
      ros-$ROS_DISTRO-nav2-bringup ros-$ROS_DISTRO-slam-toolbox \
      python3-colcon-common-extensions python3-serial

## 2. Workspace

    # Jedna procedura: repo w ~/ugv, workspace w ~/ugv/ros2_ws
    cd ~/ugv && ./install.sh --ros2   # buduje ros2_ws w miejscu
    source install/setup.bash

## 3. ESP32 jako /dev/ugv-esp32 (udev)
Kanoniczny alias to `/dev/ugv-esp32` (ta sama nazwa w
`config/ugv.yaml` i `ugv_bridge/config/bridge.yaml`; pilnuje tego
`tests/test_esp32_port_alias.py`). Reguła
`ugv_bringup/systemd/99-ugv-esp32.rules` dopasowuje nie tylko
generyczne VID/PID Espressif (303a:1001, wspólne dla płytek
ESP32-S3/C3), ale też numer seryjny konkretnej płytki UGV — inaczej
alias mógłby wskazać obce ESP32. Numer seryjny jest w regule jako
placeholder `TBD_SERIAL_ESP32_UGV` i trzeba go wpisać przed
instalacją; do tego czasu symlink celowo nie powstaje
(fail-closed). Odczyt numeru z podłączoną płytką (urządzenie
`ttyACMx` potwierdź w `lsusb`/`dmesg`):

    udevadm info --attribute-walk --name=/dev/ttyACM0 \
      | grep -E 'idVendor|idProduct|serial'

Wpisz odczytany `serial` w miejsce placeholdera w
`src/ugv_bringup/systemd/99-ugv-esp32.rules` (jeśli płytka nie
wystawia serial, użyj topologii portu `KERNELS==...` z tego samego
attribute-walk — nie zgaduj wartości), potem:

    sudo cp src/ugv_bringup/systemd/99-ugv-esp32.rules /etc/udev/rules.d/
    sudo udevadm control --reload && sudo udevadm trigger
    ls -l /dev/ugv-esp32   # ma wskazywać ttyACMx płytki UGV

## 4. Start ręczny

    source /opt/ros/$ROS_DISTRO/setup.bash
    source ~/ugv/ros2_ws/install/setup.bash
    ros2 launch ugv_bringup ugv.launch.py
    # opcjonalnie: battery_profile:=12S, geometria/czujniki, np. lidar_z:=0.42
    ros2 topic echo /ugv/status

## 5. systemd (start przy boocie)

Jednorazowo utwórz użytkownika usługi i daj mu dostęp do portu szeregowego:

    sudo useradd -m -s /bin/bash ugv   # jeśli nie istnieje; repo w /home/ugv/ugv, workspace /home/ugv/ugv/ros2_ws
    sudo usermod -aG dialout ugv

W unitach (`src/ugv_bringup/systemd/ugv.service`,
`ugv-vizanti.service`) ustaw `Environment=ROS_DISTRO=` zgodnie z systemem
(Ubuntu 22.04 -> `humble`, 24.04 -> `jazzy`) oraz `User`/ścieżki, jeśli
repo nie jest w `/home/ugv/ugv`. Potem zainstaluj unity:

    cd ~/ugv && ./install.sh --systemd   # ugv.service + ugv-panel.service + udev
    # sekrety panelu REAL: /etc/ugv/panel.env (chmod 600), patrz ugv-panel.service
    sudo systemctl enable --now ugv.service ugv-panel.service
    sudo systemctl enable --now ugv-vizanti.service   # po instalacji Vizanti, pkt 6
    systemctl status ugv ugv-vizanti

Logi (oba unity piszą do journala):

    journalctl -u ugv -f
    journalctl -u ugv-vizanti -f
    journalctl -u ugv --since today -p warning

Restart po zmianie configu/launch: `sudo systemctl restart ugv`.

## 6. Vizanti (panel web)

Konkretna instalacja i uruchomienie: `SIEC_I_VIZANTI.md` (gałąź `ros2`
repo MoffKalast/vizanti, `ros2 launch vizanti_server
vizanti_server.launch.py`, panel http://<IP_SBC>:5000, rosbridge 5001).
Jako usługa: `ugv-vizanti.service` z pkt 5.

## 7. Status testów
W środowisku przygotowania M2 ROS 2/colcon NIE były zainstalowane:
budowa colcon i uruchomienie launch = NIEWYKONANO. Polecenia powyżej
są procedurą do wykonania na SBC; składnia Python/YAML/XML i logika
mostu przetestowane na hoście (tests/test_bridge_logic.py).
