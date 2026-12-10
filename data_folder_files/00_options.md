# 窓の初めの設定（SysID 統合版・BBA 統合版）

- **作った日：** 2026-12-10。
- **元のファイル：** `system-identification/data_folder_files/00_options.md`（git で配る）。`~/CERN-Flight_Simulator-Data/` にあるのは写し。直すときは元を直して、もう一度写す（コマンドは `00_commands.md` の 1）。
- **印の意味：** 【決】は本人が決めた値。印の無い値は提案で、計画書で決める。
- **起動のコマンド：** `00_commands.md`。

## 1. SysID 統合版（`SysID_corrector_and_mover_GUI.py`）

| 欄 | 値 | 注意 |
|---|---|---|
| インターフェース | `ATF2_Ext` | シミュレーションは `ATF2_Ext_RFT` |
| BPM | 24 台（11/19 の 20 台に MPREIP・MQD20X・MQM12FF・MQM13FF を足す） | 20 台のままだと、QD2AFF・QF1FF・QD0FF のムーバーの下流に BPM が無く、判定できない |
| Actuators | 全部。最初の試しは、埋もれた台だけ（2 節） | 「Load actuators」でファイルから選べる |
| Use response bounds | オン | |
| S/N lower bound ／ Fraction of downstream | 1【決（暫定）：2026-12-08】／ 50% | S/N ＝ \|ΔO\| ÷ σ |
| BPM reading limit ／ Margin | 2 mm【決】／ 0.8 | |
| Corrector \|setting\| limit ／ Mover \|position\| limit | 5 A【決】／ 1000 µm【決】 | |
| Max attempts ／ Max raise | 3 ／ ×3 | |
| First amplitudes from | 前の SysID のフォルダ（例：11/20 の `ATF2_Ext_20261120_110726_KickerQM_Orbit`） | 台ごとの初めの振幅を、そのフォルダの応答と、当日の雑音と軌道から計算する |
| Initial amplitudes file | 空 | 入れると、ファイルにある台は First amplitudes from より優先される |
| Initial hkick ／ vkick | 計画書で決める | First amplitudes from に無い台に使われる。起動時は 0.01 が入っている。11/20 は 0.01 A のままで、補正電磁石 11 台の応答が雑音に埋もれた |
| Mover initial X ／ Y | 100 µm | 11/20 は 100 µm で、判定できたムーバーの面はすべて S/N 1 の下限に届いた |
| Number of cycles | 1 | |
| Noise sigma | 空（START のときに測る）、shots 1800 | 1800 ショットは、3.12 Hz で 10 分 |
| Probe shots | 3 | |
| Jump（上流の S/N の中央値 ／ ショット） | 0.5 ／ 5σ・50% | |
| No beam：shot-to-shot ／ Noise median sigma ≤ | 5 ／ 0.2 mm | |
| Retry actuators skipped earlier | オフ | |
| BPM samples（1 状態のショット数） | 計画書で決める（11/19 は 10） | |
| Data folder | 新しいフォルダ | 名前の最後に `_SN<下限>` が付く |

## 2. 最初の試し：応答が雑音に埋もれた台だけを振り直す

1 節との違いだけを書く。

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
| Remove coupling ／ Subtract incoming jitter ／ Transmission threshold | 計画書で決める | |
