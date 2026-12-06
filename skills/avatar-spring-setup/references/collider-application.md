# スカート用コライダーの登録と保持

既存のスカートチェーンへ、太ももカプセルとチェーン専用の球状ガードを追加します。新規制作でも再調整でも、先に揺れ骨・ウェイト・部位別計画を`spring-setup.py`で登録します。骨やウェイトをこの工程で再生成しません。

## 観察から設定を作る

[配置](skirt-placement.md)に従い、モデルの脚の太さ・衣装との間隔からパラメーターを決めます。左右脚、対象チェーン、壁を作る連続した2関節、作用する脚を明示します。全スカートへ他方向の壁まで一括適用しません。髪・袖の参照は保持します。

`apply-skirt-colliders.py`は保存Blendの実骨からworld点を採取し、共通の配置計算を使ってVRM Add-onへ登録します。入力例の骨名と数値は説明用です。モデルごとに置き換えます。

```json
{
  "armature": "Rig",
  "legs": {"left":["upper_leg.L","lower_leg.L"],"right":["upper_leg.R","lower_leg.R"]},
  "body_origin": [0,0,0],
  "parameters": {"capsuleStart":0.1,"capsuleEnd":0.88,"capsuleRadius":0.068,"wallRadius":0.45,"hitRadius":0.016,"clearance":0.012},
  "chains": [{"name":"skirt_front","mid":"skirt_front_mid","end":"skirt_front_end","owners":["left","right"]}],
  "straps": [],
  "output_blend": "/absolute/path/to/work/skirt-trial.blend"
}
```

- `body_origin`はBlenderのZ-up worldで、体の中心軸上の点です。脚とスカートも同じレスト姿勢で採取します。
- `mid`と`end`は対象springのjoint列で連続している骨です。`hitRadius`はmid関節に設定済みの値と一致させます。剛性・減衰などを調整する場合は、その変更を計画へ明示して先に設定します。この処理自体は物理値やcenterを変更しません。
- `straps`には、既存グループを残したまま共通脚カプセルだけを追加するチェーン名を指定します。スカートの参照は共通脚カプセル＋自分専用の壁グループに置き換えます。
- スケール・鏡映・shearを含む親変換は、配置計算が対応していないため拒否します。通すために元モデルへ無条件でTransform Applyしません。

```sh
blender --background BASELINE.blend --disable-autoexec --python-exit-code 1 --python KIT/scripts/apply-skirt-colliders.py -- CONFIG.json
```

別名Blendと配置・保持レポートを出力します。同じリグへの二重適用は拒否するので、次の試行は保存した基準コピーから始めます。既存コライダーの本体は消さず、新規UUIDで必要な追加と参照変更だけを行います。以前の別手段によるガードが既にある場合は、それを含む構成を確認し、不要な追加を避けます。

## 保存結果を検証する

スクリプトは骨の位置・親・roll、メッシュ頂点・面・UV・ウェイト・材質割り当て、MToonとノード設定、既存コライダー、対象外チェーンを比較します。実行成功だけで、全VRM設定や別ランタイムの挙動まで検証済みとは報告しません。

保存したBlendからVRMを再出力し、MToon・画像・透明度・黒い下衣などの手動編集を確認します。[衝突検証](collision-validation.md)で参照あり／なしの実応答を比較します。配置計算が正しくても、全先端が静止姿勢から押し出されていないか、脚上げでめくれないか、二球に挟まれないかは別途確認が必要です。

作業用のコライダーEmptyを表示して前後左右から確認します。大球が全身を覆うほど大きく見えても、作用先は参照するチェーンだけです。未保存のユーザー編集を再読み込みで失わないようにします。

1案と検証結果を提示し、見た目の評価はユーザーへ委ねます。接触数や代理指標を増減させるための自動調整ループは行いません。制作全体の依頼では、検証済みBlendを同じ正本へ登録して`avatar-spring-setup`の完了処理へ戻ります。
