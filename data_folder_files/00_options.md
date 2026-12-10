# 窓の初めの設定（SysID 統合版・BBA 統合版）

- **作った日：** 2026-12-10。
- **元のファイル：** `system-identification/data_folder_files/00_options.md`（git で配る）。`~/CERN-Flight_Simulator-Data/` にあるのは写し。直すときは元を直して、もう一度写す（コマンドは `00_commands.md` の 1）。
- **印の意味：** 【決】は本人が決めた値。印の無い値は提案で、計画書で決める。
- **起動のコマンド：** `00_commands.md`。
- **12/11 の方式【決：2026-12-10】：** SysID は「振った面の下流の BPM の読みの変化 \|ΔO\| の最大が 1 mm を超えたら、その振り幅で採用」。BBA は「S/N 3 以上の応答だけで R を作る」。ΔO ＝ (O₊ − O₋) ÷ 2（振る前から片側へ振ったときの変化）。
- **「1 mm を超えたら採用」の意味【決：2026-12-10 夜】：** どれか 1 台の BPM の変化が 1 mm を超えたら、その振り幅で、選んだ BPM 全部の読みを SysID の記録に残す（ほかの BPM の読みは捨てない）。列の中のどの要素を使うかは、BBA で S/N を判定するときに初めて決める。
- **12/11 の実機テストでは、この 2 つのロジック以外は使わない【決：2026-12-10 夜】。** 下の表で「使わない」と書いた欄は、その値にする。前から決まっている上限（2 mm・5 A・1000 µm）と、跳び・ビーム無しの判定は、そのまま使う。

## 1. SysID 統合版（`SysID_corrector_and_mover_GUI.py`）

| 欄 | 値 | 注意 |
|---|---|---|
| インターフェース | `ATF2_Ext` | シミュレーションは `ATF2_Ext_RFT` |
| BPM | 24 台（11/19 の 20 台に MPREIP・MQD20X・MQM12FF・MQM13FF を足す） | 20 台のままだと、QD2AFF・QF1FF・QD0FF のムーバーの下流に BPM が無く、判定できない |
| Actuators | 全部 | 「Load actuators」でファイルから選べる（2 節） |
| Use response bounds | オン | |
| Accept when ／ Target max \|dO\| | max downstream \|dO\| ≥ target ／ 1 mm【決：2026-12-10】 | 起動時はこの設定。測定中に目標を変えられる。もう一つの「S/N at a share of downstream」は使わない【決】 |
| S/N line, shown ／ Max raise (x), \|dO\| | 3 ／ ×10 | S/N は判定に使わず、図の線とログの数だけ（BBA と同じ 3）。S/N ＝ \|ΔO\| ÷ σ |
| Keep the pair below the target (at the limit or the last attempt) | オン【決：2026-12-10 夜、既定でオン】 | オン：2 mm などの上限か、3 回目の試行で 1 mm に届かない台も、そこで撮った組を残す（選んだ BPM 全部の読み）。使う要素は BBA の S/N 3 で決まる。オフ：その台はスキップ（R に列が無い）。12/10 のシミュレーション（MQD4BFF の y −1.3 mm）では、オンで 72 面中 71 面が残った（オフなら y の補正電磁石 13 台中 12 台がスキップ） |
| BPM reading limit ／ Margin | 2 mm【決】／ 0.8 | |
| Corrector \|setting\| limit ／ Mover \|position\| limit | 5 A【決】／ 1000 µm【決】 | |
| Max attempts ／ Max raise (x), S/N | 3 ／ ×3 | Max raise (x), S/N は前の方式（S/N at a share）だけで使う |
| First amplitudes from | 空【決：使わない】 | 入れると、台ごとの初めの振幅を前のフォルダの応答から計算する（12/9 に足した別のロジック） |
| Initial amplitudes file | 空 | |
| Initial hkick ／ vkick | 計画書で決める | 全部の補正電磁石がこの振幅から始まる。起動時は 0.01 が入っている。0.01 A から始めても、1 回に最大 10 倍まで上げるので、3 回で 0.01 → 0.1 → 1 A まで届く（12/10 のシミュレーションは 0.136 gauss·m ＝ 0.01 A から） |
| Mover initial X ／ Y | 100 µm | 11/20 は 100 µm で、判定できたムーバーの面はすべて S/N 1 の下限に届いた |
| Number of cycles | 1 | |
| Noise sigma | 空（START のときに測る）、shots 1800 | 1800 ショットは、3.12 Hz で 10 分 |
| Probe shots | 3 | |
| Jump（上流の S/N の中央値 ／ ショット） | 0.5 ／ 5σ・50% | |
| No beam：shot-to-shot ／ Noise median sigma ≤ | 5 ／ 0.2 mm | |
| Retry actuators skipped earlier | オフ | |
| BPM samples（1 状態のショット数） | 計画書で決める（11/19 は 10） | |
| Data folder | 新しいフォルダ | 名前の最後に `_dO1mm` が付く（前の方式は `_SN<下限>`）。組ごとの各 BPM の読みと S/N は `bpm_readings.csv` |

## 2. 一部の台だけ測り直す（12/10 の昼の案：雑音に埋もれた台だけ。12/11 は使わない【決】）

12/11 の実機テストでは使わない（1 節の決定）。1 mm 方式は台ごとに振幅を上げるので、全部の台を 1 節で測れば要らない。記録のために残す。1 節との違いだけを書く。

| 欄 | 値 |
|---|---|
| Actuators | 「Load actuators」で `low_snr_actuators.txt` を読む。このファイルは `pick_low_snr_actuators.py` で作る（`00_commands.md` の 5） |
| First amplitudes from | 選んだ元のフォルダ。そのフォルダの応答から、振幅を何倍にするかが決まる |
| Data folder | 新しいフォルダ。元のフォルダに書き足さない |

- **「埋もれた」の決め方：** 振った面の下流の BPM のうち、S/N 1 以上が半分に届かない台。窓の Response bounds の下限と同じ決め方。
- **11/20 で選ぶと（Mac で 11/20 の雑音の表を使った結果）：** 補正電磁石 11 台。ZH3X・ZH4X・ZH5X・ZV8X・ZH7X・ZH8X・ZV10X・ZH9X・ZH10X・ZH1FF・ZV1FF。
  - どれも ±0.01 A で振っていた。
  - 下限に届くには、振幅が 1.4〜7.1 倍要る（0.014〜0.071 A。窓と同じく、余裕の 1.2 倍を含む）。
- **ムーバー：** 11/20 は 100 µm で、判定できた面はどれも下限に届いていた。QD2AFF・QF1FF・QD0FF は、選んだ BPM が下流に無く、判定できなかった。

## 3. BBA 統合版（`BBA_corrector_and_mover_GUI.py`）

| 欄 | 値 | 注意 |
|---|---|---|
| Trajectory data | 当日の SysID のフォルダ | どの R を使ったかを記録シートに書く |
| BPM | SysID の `bpms.txt` | 選んでいなければ自動で選ばれる |
| Force triangular matrix | オン【決】 | 11/20 は外れていた |
| PINV tolerance（rcond） | 0.01【決】 | 既定は 0.001 |
| Beta parameter | 0 | |
| Gain ／ Number of iterations | 計画書で決める（11/20 は 0.4 ／ 10） | |
| Orbit metric ／ Stop when orbit metric ≤ | Max \|BPM\| ／ 計画書で決める | LCWS の判定は Max \|BPM\| 0.1 mm |
| Corrector max strength（H ／ V） | 計画書で決める（11/20 は H 0.46 A・V 0.74 A） | 上限と、列を割る値を兼ねる |
| Mover max range | 1000 µm | |
| Remove coupling ／ Subtract incoming jitter ／ Transmission threshold | 計画書で決める | 前からある BBA の欄 |
| R from jitter-subtracted readings | オフ【決：使わない】 | 12/9 に足した、揺れを差し引いた読みから R を作るオプション |
| Model response（模型の R） | 使わない【決】 | 12/9 に足した、twiss の R を作るボタン。R は当日の SysID のフォルダから作る |
| R: only responses with S/N >= ／ sigma table | オン、3【決：2026-12-10】／ 空 | 空なら SysID が使った σ の表（記録か、フォルダの `bpm_noise_*.csv`）。11/20 のフォルダには表が無いので、`bpm-1450-1500.csv` を選ぶ。3 未満の要素は 0（使わない）。ログに列ごとの残った数、`combined_response_snr.csv` に全要素の S/N |
