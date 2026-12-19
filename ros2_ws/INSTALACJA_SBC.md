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

    mkdir -p ~/ugv_ws/src && cp -r ros2_ws/src/* ~/ugv_ws/src/
    cd ~/ugv_ws && colcon build --symlink-install
    source install/setup.bash

## 3. ESP32 jako /dev/ugv_esp32 (udev)
Sprawdź VID/PID: `lsusb` (TBD — wpisać do
`ugv_bringup/systemd/99-ugv-esp32.rules`), potem:

    sudo cp src/ugv_bringup/systemd/99-ugv-esp32.rules /etc/udev/rules.d/
    sudo udevadm control --reload && sudo udevadm trigger
    ls -l /dev/ugv_esp32

## 4. Start ręczny i systemd

    ros2 launch ugv_bringup ugv.launch.py
    ros2 topic echo /ugv/status

Usługa: dostosuj użytkownika/ścieżki w `ugv_bringup/systemd/ugv.service`
(ROS_DISTRO w Environment), `sudo systemctl enable --now ugv`.

## 5. Status testów
W środowisku przygotowania M2 ROS 2/colcon NIE były zainstalowane:
budowa colcon i uruchomienie launch = NIEWYKONANO. Polecenia powyżej
są procedurą do wykonania na SBC; składnia Python/YAML/XML i logika
mostu przetestowane na hoście (tests/test_bridge_logic.py).
