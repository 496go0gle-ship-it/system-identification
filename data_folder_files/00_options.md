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
| Actuators | 全部 | 「Load actuators」でファイルから選べる |
| Response bounds の欄（2026-12-10 夜から、使う欄だけ） | 下の 9 つ | 窓に無いもの（決まった値で固定）：S/N の割合の方式、跳び、ビーム無し（BPM・ICT）、σ の CSV、初めの振幅を前のフォルダから、スキップした台の撮り直し、終わりの雑音、Keep のチェック（常にオン）。Initial amplitudes file も窓に無い。どれも使わない【決：2026-12-10 夜】 |
| Accept at max downstream \|dO\| [mm] (live) | 1 mm【決：2026-12-10】 | 振った面の下流の BPM の \|ΔO\| ＝ \|O₊ − O₋\| ÷ 2 の最大がこれ以上なら、その振り幅で、選んだ BPM 全部の読みを記録する。測定中に変えられる（次の組から） |
| Raise per try at most (x) | ×10 | 足りないとき、次の振り幅は「比例で 1.1 mm になる振り幅」。ただし前の振り幅の 10 倍まで |
| Tries per actuator | 3 | 1 台で振る組（± 1 組）の数。3 回目でも 1 mm に届かなければ、その組を残す |
| BPM reading limit ／ Margin to the limit | 2 mm【決】／ 0.8 | 振っている間、選んだ BPM のどれも \|読み\| が 2 mm を超えないようにする。振り幅は、今の読みから 2 mm までの余裕の 8 割までにする。上限のせいで 1 mm に届かない台は、上限で撮った組を残す【決】 |
| Probe shots | 3 | 振った直後にこのショット数を読み、2 mm を超えたら記録せずに戻して振り幅を下げる |
| Corrector \|setting\| limit ／ Mover \|position\| limit | 5 A【決】／ 1000 µm【決】 | |
| Noise at START: shots | 1800 | START のときに BPM の雑音 σ を測る（S/N ＝ \|ΔO\| ÷ σ の σ）。1800 ショットは 3.12 Hz で 10 分。表はフォルダの `bpm_noise_*.csv` で、BBA の S/N 3 もこれを使う |
| Initial hkick ／ vkick | 計画書で決める | 全部の補正電磁石がこの振幅から始まる。起動時は 0.01 が入っている。0.01 A から始めても、1 回に最大 10 倍まで上げるので、3 回で 0.01 → 0.1 → 1 A まで届く（12/10 のシミュレーションは 0.136 gauss·m ＝ 0.01 A から） |
| Mover initial X ／ Y | 100 µm | 11/20 は 100 µm で、判定できたムーバーの面はすべて S/N 1 の下限に届いた |
| Number of cycles | 1 | |
| BPM samples（1 状態のショット数） | 計画書で決める（11/19 は 10） | |
| Data folder | 新しいフォルダ | 名前の最後に `_dO1mm` が付く（前の方式は `_SN<下限>`）。組ごとの各 BPM の読みと S/N は `bpm_readings.csv` |

## 2. 一部の台だけ測り直す（12/10 の昼の案）

12/11 は使わない【決】。2026-12-10 夜から、窓に「First amplitudes from」が無いので、この案は窓ではできない。12/10 昼の版の手順は git の履歴（`cef407c`）にある。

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
