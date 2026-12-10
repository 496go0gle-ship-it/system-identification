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
| Response bounds の欄（2026-12-10 夜から、使う欄だけ） | 下の 10 個（BPM limit on は 12/10 夜に足した） | 窓に無いもの（決まった値で固定）：S/N の割合の方式、跳び、ビーム無し（BPM・ICT）、σ の CSV、初めの振幅を前のフォルダから、終わりの雑音、Keep のチェック（常にオン）。Initial amplitudes file も窓に無い。どれも使わない【決：2026-12-10 夜】。スキップした台の撮り直しは、ボタン「Retake skipped actuators」で戻した（下の行）【決：2026-12-10 夜】 |
| Accept at max downstream \|dO\| [mm] (live) | 1 mm【決：2026-12-10】 | 振った面の下流の BPM の \|ΔO\| ＝ \|O₊ − O₋\| ÷ 2 の最大がこれ以上なら、その振り幅で、選んだ BPM 全部の読みを記録する。測定中に変えられる（次の組から） |
| Raise per try at most (x) | ×10 | 足りないとき、次の振り幅は「比例で 1.1 mm になる振り幅」。ただし前の振り幅の 10 倍まで |
| Tries per actuator | 3 | 1 台で振る組（± 1 組）の数。3 回目でも 1 mm に届かなければ、その組を残す |
| BPM limit ／ Margin to the limit | 2 mm【決】／ 0.8 | 振っている間の BPM の上限。何に掛けるかは次の行で選ぶ。振り幅は、上限までの余裕の 8 割までにする。上限のせいで 1 mm に届かない台は、上限で撮った組を残す【決】 |
| BPM limit on（2026-12-10 夜から） | reading itself（読みそのもの）【決：12/11 はこれ、本人「読みそのもので一旦いいよ」】 | **reading itself：** \|読み\| ＝ \|O₀ ± ΔO\| ≤ 2 mm。余裕は 2 mm − \|O₀\| なので、振る前に 0.75 mm より大きくずれている BPM があると 1 mm とぶつかる。振る前から 2 mm を超えている BPM は上限から外れる（その BPM には上限が無い）。**change from before（変化量）：** 振る前の軌道からの変化 \|読み − O₀\| ≤ 2 mm を、全部の BPM に掛ける。振る前の軌道は、台ごとに振る直前に読み直す。本人の指示で切り替えられるようにした（「何もいじっていない状態でも読みは数 mm 程度になる。2 mm のリミットはぶつかりやすいし、かといって上限がないわけではない」） |
| Probe shots | 3 | 振った直後にこのショット数を読み、最後のショットが 2 mm を超えたら記録せずに戻して振り幅を下げる。最後のショットで見るのは、振った直後の 1 ショット目が、振る前のパルスを読むことがあるため（12/9） |
| Corrector \|setting\| limit ／ Mover \|position\| limit | 5 A【決】／ 1000 µm【決】 | |
| Noise at START: shots | 100【決：2026-12-10 夜】 | START のときに BPM の雑音 σ を測る（S/N ＝ \|ΔO\| ÷ σ の σ）。100 ショットは 3.12 Hz で 32 秒（1800 なら 10 分）。表はフォルダの `bpm_noise_*.csv` で、BBA の S/N 3 もこれを使う。同じフォルダの 2 回目からの START と撮り直しは、測り直さずにこの表を使う |
| Retake skipped actuators（ボタン） | 押したときだけ | 下の「スキップした台の撮り直し」を見る |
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

## スキップした台の撮り直し（ボタン「Retake skipped actuators」、2026-12-10 夜）

- **いつ使うか：** ビームが止まった間などに、台が「skipped」になったとき。窓はビームが止まっても止まらず、止まっている間の台はプローブで 2 mm を超えたと見なされて、3 回とも撮れずにスキップになる。
- **パネルの表示：** 「Skipped in this folder: 2 (ZV10X, ZH1FF)」のように、データのフォルダでスキップになった台が出る。START だけでは、スキップした台は撮り直さない。
- **操作：** ビームが戻ったことを見張りの図で確かめる → データのフォルダはそのまま → 「Retake skipped actuators」を押す → 出てくる一覧を確かめて Yes。
- **撮り直しの中身：**
  - スキップした台だけを、まだ撮っていない台と同じに扱う。初めの振り幅（Initial hkick／vkick、Mover initial）から、Tries per actuator（3 回）。スキップしたときの振り幅は使わない（ビームが止まっている間に下げた値なので）。
  - 採用した台は、そのまま残す（撮り直さない）。まだ撮っていない台（途中で STOP した場合）も撮る。
  - BPM の雑音 σ は、そのフォルダの最初の START で測った表を使う（測り直さない）。
  - 判定は同じ（1 mm、2 mm、ハードの上限、3 回目で届かなければその組を残す）。
- **シミュレーション（2026-12-10 夜）：** ビームを止めてスキップになった 6 面（ZV10X、ZH1FF、QF9AFF の x・y、QD4BFF の x・y）を撮り直すと、31 秒で 6 面とも採用（1 mm に届いた 5 面、ZV10X は上限で 0.54 mm の組を残した）。

