# ブランチ `atf2-ext-orbit-analysis` の変更内容（system-identification）

ベース：`flight-simulator-framework/system-identification` の `master`（`3e7f4ab`）
英語版：[CHANGES_atf2-ext-orbit-analysis.en.md](CHANGES_atf2-ext-orbit-analysis.en.md)

新しいファイル：`SysID_corrector_and_mover_GUI.py`。`SysID_GUI.py` と `SysID_QM_GUI.py` は変更していません。

## 何をするか
1回の SysID で、補正電磁石と四極ムーバーをまとめて振ります。順番は一覧の順（補正電磁石が先、そのあとムーバーをビームラインの順）です。それぞれの測定方法は、既存のアプリと同じです。

| アクチュエータ | 測定方法（元のアプリ） | データファイル |
|---|---|---|
| 補正電磁石 | 今の設定値を中心に ± に振り、振り幅を自動調整（`SysID_GUI.py`） | `DATA_<補正電磁石>_<p\|m><回>.pkl` |
| 四極ムーバー | x 方向に ±、続けて y 方向に ± に動かし、方向ごとに元の位置へ戻す（`SysID_QM_GUI.py`） | `DATA_<四極>_<x\|y>_<p\|m><回>.pkl` |

すべて1つのフォルダに保存するので、同じフォルダに `ComputeResponseMatrix_GUI.py`（補正電磁石）と `ComputeResponseMatrix_QM_GUI.py`（四極ムーバー）の両方を使えます。選んだ機器は、`actuators.txt`（再開用）、`correctors.txt`、`quadrupole_movers.txt` に保存します。

## 画面
- 補正電磁石と使えるムーバーを、1つの一覧にまとめて表示します。名前のパターン入力も両方に使えます（例：`ZH*, QM1*FF`）。
- 補正電磁石の設定：既存の欄（最初の振り幅、最大の強さ）をそのまま使います。
- ムーバーの設定：新しい欄 **Mover initial X/Y [um]**（既定 100）と **Max mover range X/Y [um]**（既定 1000）を追加しました。既定値は SysID QM と同じです。
- 目標の軌道の振れ幅、繰り返し回数、BPM のサンプル数、測定モード（軌道・エネルギー・強度）は両方に共通です。

## 使えるムーバー
`ATF2_Ext` と `ATF2_Ext_RFT` では、最終収束系の四極22台だけを表示します：`QM16FF`、`QM15FF`、`QM14FF`、`QM13FF`、`QM12FF`、`QM11FF`、`QD10BFF`、`QD10AFF`、`QF9BFF`、`QF9AFF`、`QD8FF`、`QF7FF`、`QD6FF`、`QF5BFF`、`QF5AFF`、`QD4BFF`、`QD4AFF`、`QF3FF`、`QD2BFF`、`QD2AFF`、`QF1FF`、`QD0FF`。
- 2026-11-19 の実機データでムーバー位置が読めた四極です。取り出しラインの四極 `QF1X`〜`QF21X` にはムーバーがありません（SysID QM では一覧に出てしまいます）。
- 研究セットアップ（`orbit_correction_setup_1101`）では、このうち21台を使っています。最後の補正電磁石 `ZH1FF`・`ZV1FF` より上流にある `QM16FF` だけを除いたものです。
- それ以外のインターフェースでは、`get_quadrupole_movers_names()` が返すムーバーをすべて表示します。

## SysID と SysID QM を別々に使う場合との違い
- **再開：** ムーバーも、データファイルがすでにある測定は、どの回でも測り直しません。SysID QM は、2回目以降の回では測り直します。
- **プロットの位置の印：** ATF2 Ext の並びには BPM 名が入っているので、ムーバーの位置は同じ四極にある BPM（`QM15FF` → `MQM15FF`）で表示します。

## 確認結果（RF-Track シミュレーション、`ATF2_Ext_RFT`）
- `ZH1X`、`ZV1X`、`QM15FF`、`QD0FF` を1回振った結果：データファイル12個、プロット6回（`ZH1X`、`ZV1X`、`QM15FF:x`、`QM15FF:y`、`QD0FF:x`、`QD0FF:y`）。補正電磁石もムーバーも元の値に戻り、もう一度実行しても何も測り直しませんでした。
- そのフォルダから、補正電磁石の応答行列（`ZH1X`、`ZV1X`）と四極ムーバーの応答行列（`QM15FF`、`QD0FF`、x と y）の両方を計算できました。
- 画面は51項目（補正電磁石29台＋ムーバー22台）で開き、3つの選択ファイルを書き分けました。
- 実機での動作と、画面の START ボタンからの実行は確認していません。

## 選択ファイルの読み込みとログ（追加）
- **選択ファイル：** 「Load actuators」で、区切りは改行・空白・カンマ、`#` はコメントとして読みます。ムーバーは `QM15FF`、`qm15ff`、`QM15FF:x`、`MQM15FF`（四極の BPM 名）のどれでも選ばれます。読み込み後に、選ばれた補正電磁石とムーバー、選ばれなかった名前と理由（ムーバーの無い四極か、一覧にない名前か）を画面とターミナルに出します。名前のパターン入力が残っていると選択を上書きするので、読み込み時に消します。BBA 統合版と同じ規則です。
- **ターミナルのログ：** 開始時に補正電磁石とムーバーの一覧と単位を出し、振るたびに補正電磁石は強度の単位（実機 A）、ムーバーは µm で「元の値 → 振った値（変化量）」を出します。ムーバーは動かした後の読み戻し位置も出し、15 µm 以上ずれると `WARNING` を出します。各機器のあとに、軌道の最大変化と次の振り幅を出します。
- 確認（RF-Track）：補正電磁石6台＋ムーバー5台を測定し、ムーバーの x/y の DATA ファイルができ、上のログが出ることを確認。

## ムーバーの読み戻しの確認（追加）
- 動かした後に、読み戻した設定値とエンコーダの移動量を出します。設定値が要求から 15 µm 以上ずれたとき、またはエンコーダの移動量の大きさが要求と 15 µm 以上違うときに `WARNING` を出します。エンコーダは大きさで比べ、向きが逆なら「encoder counts opposite to the setpoint」と表示します（実機では `QF1FF`・`QD0FF` の x がそうでした）。

## 設定・経過・ログの記録と、設定の読み戻し（追加）
- **理由：** 実機の SysID（2026-11-19）で、±0.01 A の振りが BPM の雑音に埋もれたコレクタが多く、ZH7X の列は測定中の軌道の跳びで壊れていました。ところが、測定のあとから「何の設定で、どの振りがどれだけ効いたか」を追えませんでした。BBA 統合版と同じように記録を残します。
- **変更：**（新しいファイル `system_identification/run_record.py`）
  - データフォルダの `sysid_settings.json` に、START を押した時点で書きます。
    - `settings`：画面の設定すべて
      - インターフェース、フォルダ、測定モード
      - アクチュエータ、BPM
      - 最初の振り幅、Target orbit excursion、最大電流
      - ムーバーの最初の振り幅と上限、Niter、BPM samples、単位
      - コードのコミット番号（取れないときは git の理由）
    - `runs`：START・再開ごとに1件ずつ足していきます（上書きしない）。
      - 開始・終了の時刻と、測った組の数
      - 終わり方：finished、stopped（STOP、またはコレクタが元に戻らない）、error（理由つき）
      - `running` のまま残っていれば、途中で落ちたということ
    - `excitations`：± の1組ごとに、振り幅、軌道の最大変化とその BPM、雑音との比（signal/noise）、次の振り幅。
  - 1組ごとにターミナルへ `signal/noise` を出し、3 未満なら「この応答は当てにならない（振り幅か BPM samples を増やす）」と WARNING を出します。雑音は、2つの状態のショットのばらつきから求めます：√(σ₊² + σ₋²) / (2√ショット数)。
  - 実行中にターミナルに出た行を、時刻つきで `sysid_log.txt` に書き足します（モードの切り替えと復元の行も含む）。
  - フォルダ欄の「…」で `sysid_settings.json` のあるフォルダを選ぶと、最後の回の設定を画面に戻し、最後の回の終わり方と、雑音に埋もれた振りの一覧を表示します。
  - 記録に失敗しても測定は止めません（警告を出すだけ）。
- **確認（RF-Track、`ATF2_Ext_RFT`、コレクタ2台＋ムーバー2台）：**
  - 最後まで済んだ回は `finished`、6組が記録され、ログは 50 行でした。
  - 1組目のあとに STOP を押すと `stopped`（STOP pressed）でした。
  - 測定中に `set_correctors` が例外を出すと `error` と理由が残りました。
  - 同じフォルダで Niter 2 にして再開すると、`runs` が2件になり（2件目は resumed）、1回目の組は飛ばして2回目の6組だけ測りました。
  - 新しい窓に読み戻すと、設定と選択が戻りました。
  - 実機ではまだ確認していません。
- 気づいた点（変えていない）：`SysID_GUI.py` の誤差棒は「ショット数」の代わりに「BPM の数」の平方根で割っています（`nsamples = stdx.size`）。グラフの誤差棒だけの問題で、記録の signal/noise は正しいショット数で計算しています。

## 振り幅を、応答の下限と上限で 1 台ずつ決める（Response bounds、追加、2026-12-09、未コミット）
- **理由：** 自動調整は「選んだ BPM の中での最大の変化」を目標に合わせるので、実機（2026-11-19・20）では下流の BPM の半分以上が雑音以下のコレクタが約半分ありました。跳んだ組（ZH7X）も R に入りました。本人の 12/9 の要件（S/N の下限、読み 2 mm・コレクタ 5 A・ムーバー 1000 µm の上限、上流は 0、届かなければスキップ、ビームが落ちたら再開できる）に合わせました。精査は `corrector-mover-bba-notes/sysid-requirements-review-1209.md`。
- **変更：**
  - 新しいファイル `system_identification/amplitude_bounds.py`（Qt に依らない関数）：雑音の表、BPM の上流と下流、S/N（|ΔO| ÷ σ）、上限からの振り幅、採否、跳びとビームの確かめ。
  - 画面に「Response bounds」の欄を足しました（既定でオン。オフなら前の自動調整）。下限 S/N と割合は測定中に変えられ、次の組から効きます。
  - START 時に、何も振らずに BPM を読み（既定 1800 ショット）、`NOISE_<日時>.pkl` と `bpm_noise_<日時>.csv` をフォルダに残します。表のファイルを選べばそれを使います。
  - 1 台（ムーバーは 1 面）ずつ：設定の直後に 2 ショット読み（プローブ）、ビームが無ければ戻して一時停止、読みが上限を超えていれば戻して振り幅を下げる。＋ と − を記録したら、ビーム → 読みの上限 → 跳び → 下限の順に判定し、採用・撮り直し（最大 3 回、1 回に 3 倍まで）・スキップ（理由付き）を決めます。捨てた組は `rejected_pairs/` に移すので、R には入りません。
  - `sysid_settings.json` に `decisions`（台ごとの採否）と `events`（雑音、ビーム無し、プローブで上限超え、古い片側の組）を足し、各組の `bounds` に BPM ごとの S/N を残します。
  - 同じフォルダでの再開：採用済みの組は撮らず、記録もそのまま。スキップした台は「Retry actuators skipped earlier」のときだけ撮り、試行を使い切った台は最後の振り幅から続けます。片側だけの組が 60 秒より古ければ、両側を撮り直します。
  - 見張りの図：BPM ごとの符号付き S/N（下限の線、上流の網掛け）と、± の読みの最大値（2 mm の線）。図をダブルクリックすると別窓。
- **確認：**
  - `tests/test_amplitude_bounds.py`：単体テスト 14 件、すべて通過。
  - `tests/sim_bounded_sysid.py`（RF-Track、`ATF2_Ext_RFT`、コレクタ 6 台とムーバー 2 台の 4 面、BPM 24 台、跳びとビーム停止を仕込む）：8 項目すべて通過。下限 S/N 1 で 10/10 採用、記録の読みは最大 1.89 mm、採用した組だけがフォルダに残り、応答行列のコードで R ができました。
  - `tests/gui_bounds_check.py`（画面を offscreen で開く）：9 項目すべて通過。
  - シミュレーションで見つけて直したこと：再開のとき、採用済みの組の記録を初めの振り幅で上書きしていました。
  - 実機ではまだ確認していません。

## ビーム無しの判定の追加、初めの振り幅の逆算、窓を試すランチャー（追加、2026-12-09、未コミット）
- **理由：** 本人の問い（ビームが無いと読みは 0 ではなく激しく変化するのでは、設定した S/N から初めの振り幅を逆算できないか、0.8〜2.0 倍の 2.0 倍は取り払ったか、自分で窓を動かしたい）。
- **変更：**
  - `amplitude_bounds.py`：`shot_scatter()`・`scatter_check()`（続く 2 ショットの差 ÷（√2 σ）の BPM の中央値が `beam_scatter_max` 5 を超える組が半分以上ならビーム無し）、`probe_beam_check()`（プローブの後ろの 2 ショットと、上流の BPM と振る前の軌道の比べ）、`noise_check()`（START の σ の中央値が `noise_max` 0.2 mm を超えたら使わない）。`beam_check()` は σ を渡すと散らばりも見る。`probe_shots` の既定を 3 にした。
  - `amplitude_bounds.py`：`ReferenceResponse.from_folder()`（前の SysID のフォルダの ± の組から、振り幅あたりの応答を読む。振り幅は状態の bdes / xdes / ydes の差の半分）と `start_amplitude()`（下限 × 1.2 に要る振り幅、読みの上限、ハードの余裕、参照の振り幅 × `start_max_factor` 10 の小さい方。応答が雑音に埋もれていれば「少なくとも」の値）。
  - 新しいファイル `system_identification/start_amplitudes.py`：前日に、初めの振り幅の表を出す。`--write` で Initial amplitudes file を書く。
  - 画面：「No beam: shot-to-shot >」「median sigma <=」「First amplitudes from」の欄。オンのとき、Auto-adjust factor（0.8〜2.0）と Target orbit excursion を灰色にする。
  - RESUME の後と、跳び・ビーム無しの組の後は、振る前の軌道をその組から作らず、読み直す。
  - 小さい画面：設定の欄（Options）をスクロールできるようにし、窓の中の図は 300 ピクセルより低くしない。「Plot in own window」で、組ごとに更新される図の別窓を開く（データが無くても開く）。ランチャーの `--plot-window` で初めから開く。
- 2026-12-09（本人の試しを受けて）
  - ビーム無しで、すぐ一時停止しない。アクチュエータを戻し、1 秒待って同じ組を ＋ から撮り直す。3 回（欄「then take again before pausing」）続けてビームが無いときだけ一時停止する。11/20 14:30〜14:40 の生データでは、1〜5 ショットの瞬低が 10 分に 8 回あった。撮り直しは記録の events に「beam dip」として残る。
  - 「No beam: shot-to-shot >」は 3 より下げられない。1 にすると、ビームがあっても止まった（ビームがあれば約 0.7）。止まったときの文に、超えた欄と値を出す。
  - 雑音の表をファイルから読んだときは、START の直後に 10 ショット読み、BPM の 30% 以上が表の σ の 3 倍より広がっていれば、理由を出して止める（中央値からの絶対偏差で見るので、跳び 1 発では止まらない）。実機の表をシミュレーションに入れて、63 面中 0 面しか採用されなかったのを防ぐ。11/19・11/20 の 410 状態に当てはめると、止まるのはビームが 8 ショット暴れた 1 状態だけ。
  - 単体テスト 20 件、画面の確かめ 15 項目、シミュレーションの確かめ（瞬低 の撮り直しを含む）すべて通過。
- 2026-12-09（本人のチェック項目を受けて）
  - 雑音の測定の生のショットを CSV でも残す（`NOISE_<日時>_shots.csv`）。もらった BPM の xlsx と同じ並び（1 行 1 ショット、「<BPM> X (um)」「<BPM> Y (um)」）なので、σ を別の方法で計算し直せる。
  - 「No beam: ICT」（既定はオフ）：オンにすると、状態ごとに 1 回読む ICT と、プローブの後に読む ICT が、しきい値（既定 0.05）より小さいときも「ビーム無し」にして、1 秒おいて撮り直す。既定の名前は DR の ICT `BIM:DR:nparticles`（11/19・11/20 の中央値 0.29、ビームがあるときの最小 0.115）。その名前をインターフェースが読めなければ、START で理由を出して止める。
  - 新しいフォルダは、START のとき名前の末尾に `_SN<S/N の下限>` が付く（例 `..._Orbit_SN1.5`）。中にファイルがあるフォルダ（再開）は名前を変えない。
  - 見張りの図の右上に、振り幅 ±A（単位つき）を大きく出す。
  - 新しいファイル `plot_sysid_responses.py`：どの SysID のフォルダでも、台ごとの応答 R と S/N の図（右上に振り幅、判定、時刻）、全部の PDF、数値の CSV を作る。
  - シミュレーション：模型の BPM の雑音を、σ の表に BPM ごとに合わせる（`sim_bounded_sysid.RealNoise`、ランチャーは既定で 11/20 14:30〜14:40 の表。`--model-noise` で前の 10 µm）。模型の DR ICT（`BIM:DR:nparticles`）と、ICT が 1 回だけ 0 を読む出来事を足した。
  - 新しいファイル `tests/sim_bba_from_sysid.py`：シミュレーションの SysID のフォルダから BBA の窓が R を作り、同じ模型の軌道を補正できるかを確かめる。
  - 単体テスト 22 件、画面の確かめ 23 項目、シミュレーションの確かめ（実機の雑音、ICT を含む）、窓を通したセルフテストすべて通過。
- 2026-12-09（項目 2：揺れを差し引いた読み）
  - 新しいファイル `jitter_subtract_sysid.py`：SysID のフォルダの各 DATA の pkl に、揺れを差し引いた読み `bpms_jitter_subtracted` を足して、`<フォルダ>_jitter_subtracted` に書く（生の読みは `bpms` のまま）。方法は解析の V4（`analysis-1119-1120/scripts/js_v4.py`、`js_build.py`）と同じ。台より上流の BPM の x と y から、ほかの BPM の揺れを当てはめて引く。今のフォルダにある雑音の測定（`NOISE_*.pkl`）も当てはめに使う。台ごとに、交差検証の「引いた後の std ÷ 引く前の std」を出す。
  - 統合版 BBA の「R from jitter-subtracted readings」（beam-based-alignment）をオンにすると、このフォルダの差し引いた読みで R を作り、記録に `response_readings` が残る。
  - `tests/sim_bba_from_sysid.py --jitter-subtracted`：差し引いた読みの R でも補正して比べる。
  - 新しいファイル `tests/sim_gui_launcher.py`（窓を RF-Track につなぎ、ビーム停止・跳びのボタンを出す。`--selftest` で START から終わりまで自動）と `tests/sim_selection/`。`tests/sim_bounded_sysid.py` に `--beam-off scatter|zeros` と `--reference`。
- **確認：**
  - 単体テスト 18 件、画面の確かめ 12 項目、すべて通過。
  - シミュレーション（8 項目）：ビーム停止で読みが激しく変化しても、0 になっても、プローブで止まって撮り直した。S/N 3 で初めの振り幅を逆算すると、1 回目の START で 10/10 採用、試行は 21 回から 11 回に減った。
  - 窓を通したセルフテスト：S/N 1 で 3 回中 2 回は 10/10（1 回は ZH8X が試行を使い切った）、S/N 3 と参照フォルダで 10/10。
  - 11/20 の実機のフォルダで `start_amplitudes` を動かし、63 面の応答を読めた。
  - 実機ではまだ確認していません。

- 2026-12-10（BBA の窓のシミュレーション）
  - 新しいファイル `tests/sim_bba_gui_launcher.py`：統合版 BBA の窓（beam-based-alignment の `BBA_corrector_and_mover_GUI.py`）を、SysID のシミュレーションと同じ模型（まっすぐ、QF7FF のずれ、11/20 の雑音の表）につないで開く。既定では、11/20 の SysID と同じ台と BPM で模型の雑音の無い R を作り、Trajectory data に入れる。`--trajectory` で SysID のフォルダの R、`--misalign` でムーバーを 100 µm ずらした状態から始める。11/20 の BBA の設定を入れ、「Simulated machine」の窓に真の軌道（雑音の無い読み）を出す。`--selftest` は窓を出さずに補正を 1 回して終わる。
  - 確認：撮ったときの軌道からモデルの R で 3 回補正すると、真の軌道の rms x／y が 66／332 → 9／79 µm。ムーバーを 100 µm ずらした状態から 10 回で 716／2478 → 5／18 µm。
  - machine-interfaces で模型の補正電磁石の極性が逆になった（実機に合わせた）。12/10 より前に模型で撮った SysID のフォルダは、補正電磁石の列の符号が今の模型と逆なので撮り直す。`sim_bba_from_sysid.py` と `sim_bba_gui_launcher.py --trajectory` は、そういうフォルダに警告を出す。SysID のシミュレーション（`sim_gui_launcher.py --selftest`）と単体テスト 22 件は通った。
  - 手順：`corrector-mover-bba-notes/bba-sim-howto.md`。

- 2026-12-10（S/N の図を線形に、埋もれた台だけを選ぶ、データのフォルダに置くファイル）
  - S/N の縦軸を線形にした（本人の希望）：`plot_sysid_responses.py` の下の段と、SysID の窓の見張りの図の上の段（前は対数と symlog）。記録の無いフォルダ（11/20 など）では、S/N 1 の線を引く。
  - `plot_sysid_responses.py`：実機の並び（sequence）には四極電磁石が無く、その上の BPM（MQD4BFF など）しか無い。図のスクリプトはムーバーの位置を探せず、実機のフォルダでは上流と自分の BPM の色分けが無く、ムーバーが図の最後に名前順で並んでいた。窓の判定（`amplitude_bounds.bpm_sides`）と同じく、M＋名前の BPM で位置を探すようにした。`--noise` で雑音の表を指定できる。
  - 新しいファイル `pick_low_snr_actuators.py`：SysID のフォルダの応答の図の数値（`responses.csv`）から、雑音に埋もれた台を選ぶ。埋もれた＝振った面の下流の BPM のうち、S/N ≥ `--snr`（既定 1）が `--fraction`（既定 50%）に届かない（窓の下限と同じ決め方）。選んだ台を `low_snr_actuators.txt` に書き（窓の「Load actuators」で読める）、台ごとに、振幅が何倍要るかを出す。振幅そのものは、窓の「First amplitudes from」に元のフォルダを入れて、窓が決める。
  - `tests/sim_gui_launcher.py --actuators FILE|all`：選択ファイルの台だけ（または全部）を選んで開く。`--selftest` の合否は、選んだ面の数で数える。
  - 新しいフォルダ `data_folder_files/`：データのフォルダ（`~/CERN-Flight_Simulator-Data/`）に写して使う、窓の初めの設定の参照 `00_options.md` と、コピペ用のコマンド `00_commands.md`。
  - ZX（ZX1X・ZX2X）を水平（x）の補正電磁石として扱う：`plot_sysid_responses.py`・`pick_low_snr_actuators.py`・`start_amplitudes.py` は「ZH なら x、ほかは y」で面を決めていて、ZX を y で判定していた。窓とインターフェース（`hcorrs`）は ZX を x で振る。
  - **確認：**
    - 11/20 の実機のフォルダ（11/20 の雑音の表）で選ぶと、補正電磁石 11 台が埋もれていた（どれも ±0.01 A、要る倍率 1.4〜7.1）。ムーバーは 100 µm で全部届いていた。
    - シミュレーション：1 回目に 51 台（72 面）を 0.136 G·m（0.01 A）と 100 µm で振り、埋もれた 7 台を選んだ。2 回目にその 7 台だけを、1 回目のフォルダを「First amplitudes from」に入れて S/N 1 で振ると、6 台を採用（5 台は 1 回目の試行で）。下流の BPM のうち S/N 1 以上の数は、ZV1X 11/24 → 20/24、ZV2X 9/24 → 22/24、ZV3X 5/23 → 21/23、ZX2X 7/22 → 16/22、ZH6X 0/18 → 9/18、ZH8X 7/17 → 15/17。ZX1X は 3 回の試行を使い切った（2/24 → 10/24）。下限の近くでは測った S/N に雑音が混ざり、振幅を上げても比例して増えないので、要る振幅を小さく見積もる。
    - 単体テスト 22 件が通った。実機ではまだ試していません。

## 模型で古く撮ったフォルダへの警告（ムーバーに載った BPM、2026-12-10）
- machine-interfaces の RF-Track の模型は、2026-12-10 13:00 からムーバーに載った BPM も一緒に動かします。それより前に模型で撮った SysID のフォルダは、ムーバーの列の載った BPM が約 0（本当は約 −1）です。
- `tests/sim_bba_gui_launcher.py`（`--trajectory`）と `tests/sim_bba_from_sysid.py` は、そのようなフォルダに警告を出します（補正電磁石の極性の警告と同じ形）。
- SysID の窓の Response bounds（`amplitude_bounds.py`）は前から、載った BPM を下限の数えから外し、読みの上限（2 mm）には入れています。変更はありません。

## 12/11 の簡単な方式：下流の変化の最大が 1 mm で採用、各 BPM の読みと S/N の記録、読みの図（2026-12-10）
- **本人の決定（2026-12-10）：** 12/11 は「振った面の下流の BPM の読みの変化の最大が 1 mm を超えたら、その振り幅で採用」で測り、各 BPM の読みと S/N も記録に残す。BBA は S/N 3 以上の応答だけで R を作る（beam-based-alignment の同じ日の変更）。前の S/N の割合で決める方式は、今後の検証事項として残す。
- **窓の「Accept when」（`amplitude_bounds.BoundsSettings.criterion`）：**
  - `max downstream |dO| >= target`（起動時はこちら、`criterion="change"`）：ΔO ＝ (O₊ − O₋) ÷ 2（振る前から片側へ振ったときの変化）。振った面の下流の BPM（σ のある BPM。ムーバー自身の BPM と上流は除く）で \|ΔO\| の最大が目標（`change_min`、1 mm）以上なら採用。足りなければ、比例で目標の 1.1 倍（`change_safety`）になる振幅へ、1 回に 10 倍（`change_max_raise`、窓の「Max raise (x), |dO|」）まで上げる。読み 2 mm・5 A・1000 µm の上限、跳び、ビーム無しの扱いは前と同じ。
  - `S/N at a share of downstream`（`criterion="snr"`、12/9 の方式）：前と同じ。記録に `criterion` が無い前のフォルダは、こちらとして読み戻す。`BoundsSettings` の既定もこちら（前のスクリプトとテストを変えないため）。
  - 1 mm 方式では、S/N の欄は「S/N line, shown」（既定 3、BBA と同じ）で、判定には使わず、図の線とログの数だけに使う。切り替えると 1 と 3 が入れ替わる（手で変えた値は変えない）。
  - 「Keep the pair below the target (at the limit or the last attempt)」（`keep_at_limit`、既定オフ）：オンにすると、上限のせいで目標に届かない台を、上限で撮った組で残し（判定 `accepted: below the target, kept`）、最後の試行で目標に届かない組も残す。オフなら前と同じくスキップ（R に列が無い）。
  - 前の SysID のフォルダから初めの振幅を決めるとき（First amplitudes from）も、1 mm 方式では「一番大きい変化が 1.1 mm になる振幅」にする。
  - データのフォルダの名前の最後は `_dO1mm`（前の方式は `_SN<下限>`）。
- **各 BPM の読みと S/N の記録：** 判定した組ごとに、`bpm_readings.csv` に 1 BPM・1 面 1 行を足す（`amplitude_bounds.append_bpm_table`）。列：時刻、台、回、試行、振幅、判定、方式、下流の変化の最大とその BPM、BPM、面、上流／下流／自分（ムーバーに載った BPM）、判定に使った面か、振る前・＋・− の読み、ΔO、σ、S/N。使わなかった組（`rejected_pairs/`）の行も、判定の欄つきで残す。`sysid_settings.json` の組ごとの記録にも `criterion`・`change_min`・`max_change`・`max_change_at` を足した。
- **新しいファイル `bpm_readings_summary.py`：** `bpm_readings.csv` から、採用した組ごとに 1 行（判定、振幅、下流の変化の最大と BPM、振った面の下流で S/N ≥ 3 の BPM の数）を出す。`--all` で使わなかった組も。
- **見張りの図（線形の 3 段、指摘を受けて）：** 上から、ΔO［mm］（x と y、振った面は濃い色、±1 mm の線、一番大きい変化に ★）、符号つきの S/N（線は 3）、振った面の読みそのもの（振る前・＋・−、±2 mm の線）。＋ を撮った時点で下の段を描き、組の判定で全部を描き直す（`CombinedWorker.state_report`）。
- `tests/sim_gui_launcher.py`：`--criterion change|snr`（既定 change）、`--change-min`、`--keep-at-limit`。`--snr-min` の既定は窓に任せる。
- **確認：**
  - 単体テスト 29 件（1 mm 方式 7 件を足した）が通った。
  - シミュレーション（RF-Track、11/20 の雑音の表、MQD4BFF の y が −1.3 mm、51 台 72 面、0.136 G·m と 100 µm から）：
    - `Keep` オフ：72 面中 40 面を採用。スキップ 32 面（読みの上限 24 面、ハードの上限（ムーバーの 1000 µm）8 面）。**y の補正電磁石は 13 台中 ZV2X だけが残った。** MQD4BFF の y が −1.3 mm なので、上限 2 mm まで 0.7 mm（余裕 0.8 で 0.56 mm）しか動かせず、MQD4BFF が一番大きく動く台は 1 mm に届かない。
    - このフォルダの R（S/N 3 以上）で BBA（ムーバーを 100 µm rms ずらした所から 10 回）：真の軌道 rms x／y 1638／5911 → 309／4691 µm。模型の雑音の無い R（72 列）なら 15／37 µm。
    - `Keep` オン（最後の試行の組を残す前の版）：62 面を採用（うち上限で残した 22 面）、10 面は上限ぎりぎりを狙った組がプローブで 2 mm を超えて試行を使い切った。BBA は S/N 3 以上で 20／60 µm、全部の応答で 35／64 µm。
    - `Keep` オン（今の版：最後の試行の組も残す）：71 面を採用（1 mm に届いた 41 面、目標の下で残した 30 面）。ZV3X だけ、3 回目がプローブの上限で撮れず試行を使い切った。BBA（71 列）は S/N 3 以上で 17／53 µm、全部の応答で 17／44 µm。
    - 窓を通した確かめ（`tests/gui_bounds_check.py`）25 項目が通った（1 mm 方式の名前 `_dO1mm` と S/N の線 3 を足した）。
  - 実機ではまだ試していません。

## 「Keep the pair below the target」を既定でオンに（2026-12-10 夜）
- **本人の決定（2026-12-10 夜）：** 「Keep the pair below the target (at the limit or the last attempt)」は既定でオン（オフにする意味が今のところない）。「1 mm を超えたら採用」は、どれか 1 台の BPM の変化が 1 mm を超えたら、その振り幅で選んだ BPM 全部の読みを SysID の記録に残すこと。列の中のどの要素を使うかは、BBA で S/N を判定するときに初めて決める。
- **変更：** `BoundsSettings.keep_at_limit` の既定を True に、窓のチェックを既定でオンに。前のフォルダの記録に無いときもオン。`tests/sim_gui_launcher.py` の `--keep-at-limit` は既定オン（`--no-keep-at-limit` で外す）。
- **確かめ：** 単体テスト 31 件（既定がオンであること、最後の試行の組を残すこと、を足した）、窓の確かめ 26 項目が通った。コードは前から、採用した組で選んだ BPM 全部（24 台 × x・y）の読みを `DATA_<台>_p/m<回>.pkl` と `bpm_readings.csv` に残している（シミュレーションの ZH1X・ZV1X で 48 行ずつ）。

## 窓の Response bounds を、12/11 の方式で使う欄だけに（2026-12-10 夜）
- **本人の指示（2026-12-10 夜）：** 「使うやつだけ残して」「最初の BPM を測定するやつは残して」。「Keep the below target は GUI で選択できるようにしなくていい。そもそもチェックを外すタイミングがないのだから、実機運転の時に判断がブレると面倒」。
- **窓に残した 9 つ：** Accept at max downstream \|dO\| [mm] (live)（1 mm）、Raise per try at most (x)（×10）、Tries per actuator（3）、BPM reading limit（2 mm）、Margin to the limit（0.8）、Probe shots（3）、Corrector \|setting\| limit（5 A）、Mover \|position\| limit（1000 µm）、Noise at START: shots（START のときの雑音の測定）。名前を、何をするかが分かるものに変えた（前の Target max \|dO\|、Max raise (x), \|dO\|、Max attempts）。
- **窓から外したもの（`_read_bounds_settings` で決まった値に固定）：** Use response bounds（常にオン）、Accept when（1 mm だけ）、S/N の割合と S/N の線（線は 3 で固定）、Max raise (x), S/N、Keep the pair below the target（常にオン）、跳び 2 つ、ビーム無し（BPM の割合・shot-to-shot・撮り直しの回数・START の σ の中央値・ICT）、σ の CSV、終わりの雑音、First amplitudes from、Retry actuators skipped earlier。前の自動調整の欄（Auto-adjust factor、Target orbit excursion）と Initial amplitudes file も出さず、ファイルは使わない（記録からも戻さない）。
- **`amplitude_bounds.BoundsSettings.jump_and_beam_checks`（既定 True、窓は False）：** 跳びの判定、ビーム無しの判定（状態・プローブ・ICT）、START の σ の中央値の判定を、まとめて止める。窓を使わないシミュレーション（`tests/sim_bounded_sysid.py`）と前のスクリプトは、前と同じく判定を使う。
- **試行を使い切ったとき：** 3 回目がプローブで 2 mm を超えるなどで撮れなかったとき、それまでに撮れた組のうち一番大きく動いた組を `rejected_pairs/` から戻して残す（`accepted: below the target, kept`）。前はスキップしていた。
- 開始のログ行に「no jump / no-beam checks」と出る。
- `tests/sim_gui_launcher.py`：`--criterion`、`--keep-at-limit`、`--snr-min`、`--reference`、`--ict` を外した。`--selftest` は事故を入れない（`--auto-events` を付けたときだけ）。
- **確かめ：** 単体テスト 32 件（判定を止めたときのテストを足した）、窓の確かめ 19 項目（窓に無い欄、固定した値、試行を使い切ったときに一番大きい組を残す、を足した）が通った。
- **全部の台（シミュレーション、51 台 72 面、MQD4BFF の y −1.3 mm、事故なし）：** 72 面すべてを採用（1 mm に届いた 41 面、目標の下で残した 31 面。うち QM15FF:y は試行を使い切ったので一番大きい組を残した）。その R（S/N 3 以上、2028 要素中 801）で BBA（ムーバーを 100 µm rms ずらした所から 10 回）：真の軌道 rms x／y 1638／5911 → 18／65 µm。
- **判定を止めたことの意味（シミュレーション、`--auto-events`）：** ビームを止めたまま戻さないと、窓は止まらず、プローブの読みが 2 mm を超えるため、そのあとの 6 面がすべてスキップになった（組は保存されない）。ZH8X の ＋ に 1 回の瞬低を入れると、振り幅が 1/10 に下がって試行を使い、0.11 mm の組が残った。

## 雑音のショット数を 100 に、スキップした台の撮り直しをボタンで戻す（2026-12-10 夜）
- **本人の指示（2026-12-10 夜）：** 「Noise at START: shots は 100 ショットをデフォルト値にしよう」。スキップした台の撮り直しは「戻そう。操作をわかりやすく」。
- **Noise at START: shots：** 既定を 1800 から 100 に（`BoundsSettings.noise_shots`、3.12 Hz で 32 秒）。ランチャーの既定も 300 から 100 に。11/20 14:30-14:40 の読み（1851 ショット）で、窓と同じ σ（10 倍の幅より外れた読みを除いた標準偏差）を 100 ショットずつ求めると、10 分の σ に対して中央値 x 0.85・y 0.98（窓の 10〜90%：x 0.56〜1.05、y 0.86〜1.07）。MQF5BFF の x（0.45）、MQF13X の y（0.19）は小さく出る。
- **ボタン「Retake skipped actuators」：** パネルの下の段に、データのフォルダでスキップになった台の一覧（「Skipped in this folder: …」）とボタンを置いた。押すと一覧が出て、Yes で、同じフォルダで START したのと同じに始まり、スキップした台だけを撮り直す。START だけでは撮り直さない。終わりのまとめにも、スキップがあれば「press 'Retake skipped actuators'」と出る。
- **撮り直しの振り幅：** 1 mm 方式では、スキップした台を、まだ撮っていない台と同じに初めの振り幅（Initial hkick／vkick、Mover initial）から Tries per actuator の回数で撮る。前は、試行を使い切ったときの振り幅から続けていた。ビームが止まっている間のスキップでは、その振り幅は理由なく下がっている（シミュレーションの ZV10X：0.073 → 0.031 → 0.0043 gauss·m）。S/N 方式（窓を使わないシミュレーション）は前のまま。
- 同じフォルダで START し直すときの雑音の表の確かめ（10 ショットのばらつきが表の σ よりずっと大きいと止まる）は、判定を外した窓でも働く。そのときの文を「ビームが止まっているか不安定かもしれない、待って始め直す」に変えた（前は窓に無い欄「Noise sigma」を指していた）。
- `tests/sim_gui_launcher.py --retake`：`--folder` に前の実行のフォルダ（`_dO1mm` 付き）を渡すと、ボタンを押して Yes を押したのと同じに始める。
- **確かめ：** 単体テスト 32 件、窓の確かめ 22 項目（既定 100、一覧、START では撮り直さない、ボタンは Yes のときだけ一度）が通った。ビームを止めて 6 面がスキップになったフォルダで撮り直すと、31 秒で 6 面とも採用（1 mm に届いた 5 面、ZV10X は上限で 0.54 mm の組を残した）。採用済みの 4 台は撮り直さなかった。

## BPM の上限を「読みそのもの」と「変化量」で切り替える（2026-12-10 夜）
- **本人の指示（2026-12-10 夜）：** 「BPM の読み値って何もいじっていない状態でも振れる時は数 mm 程度になると思う。だから 2 mm のリミットはぶつかりやすいし、かといって上限がないわけではない。読み値そのものか変化量かで limit を切り替えられるように」。
- **`BoundsSettings.limit_on`：** `reading`（既定、今まで通り）は \|読み\| ＝ \|O₀ ± ΔO\| ≤ 上限。余裕は 上限 − \|O₀\| で、振る前から上限の外にある BPM は上限から外れる。`change` は振る前の軌道からの変化 \|ΔO\|（プローブでは \|読み − O₀\|）≤ 上限を、全部の BPM に掛ける。余裕は上限そのもの。判定（`evaluate_pair`）、プローブ（`probe_check`）、参照からの初めの振り幅（`start_amplitude`）、記録に入れた。
- **窓：** 「BPM reading limit」を「BPM limit」にし、その横に「BPM limit on」（reading itself \|O0 +/- dO\| ／ change \|dO\| from before）を置いた。記録から戻すとき、切り替えの無い前の記録は reading itself にする。`change` のときは、台ごとに振る直前に振る前の軌道を読み直す（プローブと同じショット数）。見張りの図の下の段は、`change` のとき振る前の軌道 ± 上限の破線を描く。理由の文は「changed … > 2」「change limit at …」になる。
- `tests/sim_gui_launcher.py`：`--limit-on reading|change`、`--offset-mm`（MQD4BFF の y の振る前のずれ、既定 −1.3）。
- **確かめ：** 単体テスト 36 件（変化量の上限で、ずれた BPM も動ける・上限は掛かる・プローブ、を足した）、窓の確かめ 23 項目が通った。
- **シミュレーション（全部の台 72 面、事故なし）：**

| MQD4BFF の y（振る前） | −1.3 mm |  | −2.5 mm |  |
|---|---|---|---|---|
| BPM limit on | reading | change | reading | change |
| 1 mm に届いた | 41 | 64 | 61 | 63 |
| 目標の下で残した | 31（MQD4BFF の y で 23、ムーバーの 1000 µm で 7、試行を使い切った 1） | 8（すべてムーバーの 1000 µm） | 10（MPREIP の y で 4、MQF5BFF の y で 1、ムーバーで 5） | 8（すべてムーバー） |
| スキップ | 0 | 0 | 1（QF7FF の y：ずれを作るため模型で 1095 µm 動かしてあり、初めから 1000 µm の外） | 1（同じ） |
| MQD4BFF の y の最大の読み | 1.98 mm | 2.90 mm | 3.81 mm（振る前から 2 mm の外なので上限から外れた） | 4.41 mm |
| BBA（S/N 3 以上、10 回） | 1638／5911 → 18／65 µm | 1638／5911 → 15／38 µm | 試していない | 試していない |

## σ が無ければエラーで止める（2026-12-10 夜）
- **きっかけ：** 本人が窓で「ATF2 Extraction Line RFTrack」を直接選んで START した。この模型はジッターも BPM 分解能も 0 なので、100 ショットの読みが全部同じになる。雑音の測定はそれを同じ値の読み直しとして 99/100 除き、σ が 1 つも作れなかった。その結果、63 台が数十秒で全部「no downstream BPM with a noise value」でスキップになった。本人の解釈：シミュレーション用のランチャー（`tests/sim_gui_launcher.py`）を使わなかったから。
- **本人の指示（2026-12-10 夜）：** 「例外処理でエラー出して止めるようにしよう」。
- **`amplitude_bounds.require_sigma`／`NoNoiseError`：** x か y で、選んだ BPM のどれにも σ（有限で 0 より大きい）が無ければ、例外を出す。窓は START の雑音の表を用意した直後（測った表でも、フォルダの表でも）にこれを呼ぶ。例外は「SysID error」の窓で出て、測定は止まる（台は 1 台も動かさない）。記録の終わりは error。一部の BPM だけ σ が無いときは、前と同じくその BPM を S/N から外して続ける。
- 実機で、雑音の測定中に BPM が止まって同じ値を返し続けたときも、同じく止まる（前は全部の台をスキップして進んでいた）。
- `tests/sim_gui_launcher.py`：まとめの行を「N of M judged」にした（前は判定の数によらず「all M judged」と出ていた）。
- **確かめ：** 単体テスト 37 件が通った。雑音の無い模型（`--model-noise --jitter 0 --resolution 0`）で START すると、2 秒で「no BPM noise in x: none of the 24 selected BPMs has a sigma …」のエラーで止まり、判定も DATA ファイルも 0。ふだんのシミュレーション（既定の 8 台 10 面）は 10 面とも採用。

## 撮り直しの確認窓を画面に収める（2026-12-10 夜）
- **きっかけ：** 63 台のスキップがあるフォルダで「Retake skipped actuators」を押すと、1 台 1 行の一覧で確認窓が画面の高さを超え、ボタンが画面の外に出て閉じられなくなった（本人）。
- **確認窓：** 台の名前は 10 台まで（「… and 53 more」）、スキップの理由は種類ごとに 1 行（「56 x skipped: …」）。全部の一覧は「Show Details...」（スクロールする欄）に入れた。ボタンは「Retake」と「Cancel」。既定のボタンは Cancel で、Esc でも Cancel になる（何も撮らない）。63 台で窓の高さは約 300 px。
- **パネルの表示：** 「Skipped in this folder: …」も 10 台までにした。
- **ほかの長い窓：** `show_message` を足し、20 行を超える文は残りを「Show Details...」に入れる。記録からの設定の復元、Load actuators（読み込めた台・読み込めなかった台）に使った。
- **確かめ：** 窓の確かめ 25 項目（63 台の確認窓が 8 行・高さ約 300 px で、Esc で撮り直さない、パネルの表示、を足した）、単体テスト 37 件が通った。
