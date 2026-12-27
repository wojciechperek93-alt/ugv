# Detekcja osoby/zwierzęcia/pojazdu — prawdziwy tor (nie DEMO)

Panelowe DEMO generuje zdarzenia symulowane. Ten tor liczy detekcję
z prawdziwej klatki kamery prawdziwym modelem YOLOv8 i publikuje te
same zdarzenia `/ugv/events` + status `/ugv/detection_status`, które
konsumują panel i bramki misji (alarm osoba/zwierzę zatrzymuje AUTO,
brak pokrycia zamyka zgodę — fail-closed P0-B).

## Architektura

```
kamera RTSP/USB ── LatestFrameGrabber (tylko najnowsza klatka) ─┐
temat ROS Image ─────────────────────────────────────────────────┤
                                                                 v
                              ugv_detection: letterbox -> YOLOv8
                              backend onnx (CPU) | rknn (RK3588 NPU)
                                      | yolo (ultralytics .pt)
                                                                 v
                        /ugv/events (osoba/zwierze/pojazd + bbox + dowód)
                        /ugv/detection_status (3 czasy świeżości, sesja, seq)
```

- Świeżość jak P0-B: wiek klatki, odbioru i inferencji każdy ≤ 2 s,
  błędy dekodowania/modelu pod rząd zamykają bramkę; sukces tylko na
  świeżej klatce. Brak nowej klatki z kamery (timeout grabbera) nie
  jest sukcesem — status starzeje się do `unavailable`.
- RTSP: bufor OpenCV = 1, reconnect po błędzie odczytu. Czas
  ekspozycji kamery nie jest znany węzłowi; wiek liczony od pobrania
  klatki ze źródła, więc opóźnienie kodera kamery trzeba zmierzyć
  na sprzęcie i ewentualnie zaostrzyć progi.
- Bez modelu/biblioteki/kamery: `unavailable` z powodem, zero
  udawanych detekcji. Mock (`detector_mode=mock`) tylko symulacja/testy.

## Co potrzebne sprzętowo (braki na dziś)

| Element | Stan | Uwagi |
|---|---|---|
| Kamera | **brak** | kandydat Tapo C530WS (RTSP) albo USB; RTSP URL z poświadczeniami tylko w configu SBC, nigdy w repo |
| Komputer SBC | **brak** | RK3588 (NPU) albo dowolny z CPU pod ONNX |
| Wagi modelu | **brak w repo** | YOLOv8n/s export `.onnx` (CPU) albo konwersja `.rknn` pod RK3588; licencja wag do sprawdzenia przed użyciem komercyjnym |
| Biblioteki SBC | do instalacji | `onnxruntime`, `opencv-python-headless`, `numpy`; dla NPU `rknn-toolkit-lite2` |
| Pomiar opóźnienia kamery | do wykonania | ekspozycja + koder RTSP + sieć; walidacja progów świeżości |
| Kalibracja progów | do wykonania | min_confidence, strefy, fałszywe alarmy w terenie (dzień/noc/deszcz) |

## Uruchomienie (SBC)

```bash
pip install onnxruntime opencv-python-headless numpy
# wagi np. yolov8n.onnx poza repo, ścieżka w configu:
ros2 launch ugv_perception detection.launch.py \
  source_mode:=rtsp detector_mode:=onnx model_path:=/opt/ugv/yolov8n.onnx
# camera_url ustaw w config/detection.yaml na SBC (nie commitować)
```

Wariant NPU: `detector_mode:=rknn model_path:=/opt/ugv/yolov8n.rknn`
(wymaga rknn-toolkit-lite2 na RK3588; konwersja wag poza repo).

## Testy hosta

`python3 tests/test_detection_onnx.py` — letterbox/postprocess/NMS na
syntetycznych tensorach, mock sesji ONNX i runtime RKNN, grabber
z fałszywą kamerą (reconnect, timeout, brak duplikatów klatki),
mapowanie zdarzeń osoba/zwierzę/pojazd. Testy hosta nie dowodzą
jakości modelu ani opóźnienia kamery — to walidacja sprzętowa.
