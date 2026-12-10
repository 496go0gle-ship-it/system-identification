# コピペ用のコマンド

- **作った日：** 2026-12-10。
- **元のファイル：** `system-identification/data_folder_files/00_commands.md`（git で配る）。`~/CERN-Flight_Simulator-Data/` にあるのは写し。
- **使い方：** 1 つの枠が 1 つのコマンド。同じターミナルの窓で、0 を最初に 1 回貼ってから、要るものを貼る。
- **窓の初めの設定：** `00_options.md`。

## 0. 最初に 1 回（変数を決める）

実機の PC のコードのフォルダは【要確認】。この Mac は `~/flight-simulator-framework`。

```bash
REPOS=~/flight-simulator-repositories
```

```bash
DATA=~/CERN-Flight_Simulator-Data; PY=$REPOS/venv/bin/python
```

## 1. コードを新しくする（GUI を閉じてから）

```bash
for r in machine-interfaces system-identification beam-based-alignment response-matrix; do echo "== $r"; git -C $REPOS/$r pull --ff-only; git -C $REPOS/$r log -1 --oneline; done
```

この 2 つのファイルを、データのフォルダに写し直す。

```bash
cp $REPOS/system-identification/data_folder_files/00_*.md $DATA/
```

## 2. コードの版を記録する

`status --short` に行が出たら、記録されていない変更がある。

```bash
for r in machine-interfaces system-identification beam-based-alignment response-matrix; do echo "== $r"; git -C $REPOS/$r log -1 --oneline; git -C $REPOS/$r status --short; done
```

## 3. SysID の窓を開く（ターミナルの出力を残す）

```bash
cd $REPOS/system-identification && $PY -u SysID_corrector_and_mover_GUI.py 2>&1 | tee $DATA/terminal_$(date +%Y%m%d_%H%M%S)_sysid.log
```

## 4. SysID のフォルダの応答の図を作る

フォルダを決める。いちばん新しい SysID のフォルダなら、次のコマンド。

```bash
F=$(ls -dt $DATA/ATF2_Ext_*_Orbit*/ | head -1); echo $F
```

11/20 のフォルダなら、次のコマンド。

```bash
F=$DATA/ATF2_Ext_20261120_110726_KickerQM_Orbit; ls -d $F
```

図を作る。`$F/response_plots/` に、台ごとの PNG、全部の PDF、`responses.csv` ができる。下の段の S/N の縦軸は線形（2026-12-10 から）。

```bash
cd $REPOS/system-identification && $PY plot_sysid_responses.py $F
```

## 4b. 1 mm 方式の結果を見る（12/11）

採用・スキップの 1 台 1 行は、ターミナルのログの終わり（「Response bounds summary」）。組ごとの各 BPM の読みと S/N は `$F/bpm_readings.csv`。採用した組ごとに、振った面の下流の変化の最大と、S/N 3 以上の BPM の数を出す（BBA で残る要素の目安）。

```bash
cd $REPOS/system-identification && $PY bpm_readings_summary.py $F
```

使わなかった組も見るとき（判定の理由つき）。

```bash
cd $REPOS/system-identification && $PY bpm_readings_summary.py $F --all
```

## 5. 応答が雑音に埋もれた台だけを選ぶ（一部の台だけ測り直すとき。12/11 は使わない【決】）

振った面の下流の BPM のうち、S/N 1 以上が半分に届かない台を選び、`$F/response_plots/low_snr_actuators.txt` に書く。画面に、台ごとの数と、振幅が何倍要るかが出る。

```bash
cd $REPOS/system-identification && $PY pick_low_snr_actuators.py $F --snr 1
```

雑音の表を指定するとき（フォルダに `bpm_noise_*.csv` が無いと、2 つの状態のショットのばらつきを σ に使う）。

```bash
cd $REPOS/system-identification && $PY pick_low_snr_actuators.py $F --snr 1 --noise <雑音の表.csv>
```

選んだ台だけを振り直す。SysID の窓で、次の 3 つを設定して START する（`00_options.md` の 2 節）。

- 「Load actuators」で `$F/response_plots/low_snr_actuators.txt` を読む。
- 「First amplitudes from」に `$F` を入れる。
- 新しいデータのフォルダを選ぶ。

## 6. 初めの振幅の表を、前の日に見る（First amplitudes from 用。12/11 は使わない【決】）

```bash
cd $REPOS/system-identification && $PY -m system_identification.start_amplitudes $F --noise <雑音の表.csv> --snr-min 1
```

## 7. BBA の窓を開く（ターミナルの出力を残す）

```bash
cd $REPOS/beam-based-alignment && $PY -u BBA_corrector_and_mover_GUI.py 2>&1 | tee $DATA/terminal_$(date +%Y%m%d_%H%M%S)_bba.log
```

## 8. Mac だけ：シミュレーション

SysID の窓をシミュレーションで開く。

```bash
cd ~/flight-simulator-framework/system-identification && ../venv/bin/python tests/sim_gui_launcher.py --actuators all
```

埋もれた台だけを振り直す。元にするのは、シミュレーションの 1 回目のフォルダにする。実機のフォルダは補正電磁石の単位が A で、シミュレーションの G·m と合わない。

```bash
F=$(ls -dt ~/CERN-Flight_Simulator-Data/SIM_*/ | head -1); echo $F
```

```bash
cd ~/flight-simulator-framework/system-identification && ../venv/bin/python pick_low_snr_actuators.py $F --snr 1
```

```bash
cd ~/flight-simulator-framework/system-identification && ../venv/bin/python tests/sim_gui_launcher.py --actuators $F/response_plots/low_snr_actuators.txt --reference $F
```

BBA の窓をシミュレーションで開く（模型の雑音の無い R）。

```bash
cd ~/flight-simulator-framework/system-identification && ../venv/bin/python tests/sim_bba_gui_launcher.py
```

12/11 の流れを通す：1 mm 方式で SysID を撮り（上の 1 つ目のコマンド。起動時から 1 mm 方式）、そのフォルダの S/N 3 以上の応答だけの R で BBA を開く。

```bash
F=$(ls -dt ~/CERN-Flight_Simulator-Data/SIM_*_dO1mm/ | head -1); echo $F
```

```bash
cd ~/flight-simulator-framework/system-identification && ../venv/bin/python tests/sim_bba_gui_launcher.py --trajectory $F --misalign
```
