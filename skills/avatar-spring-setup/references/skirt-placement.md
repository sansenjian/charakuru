# 配置式と診断スクリプト

## 座標を先にそろえます

入力はメートル単位のglTF Y-up world座標、同一の静止姿勢です。Humanoidの `leftUpperLeg` / `leftLowerLeg`、右脚の対応を確認し、対象スカートの骨列は階層・頂点ウェイト・見た目で確定します。

- three-vrmのnormalized骨は姿勢操作用です。コライダーを登録するnodeと親行列にはglTFのraw nodeを使います。normalized骨を動かした場合はHumanoid更新後のraw行列を取得します。配置採取中はアニメーションとSpringBone更新を止め、全点を同じ姿勢で採取します。
- `parser.getDependency('node', nodeIndex)` 等で元のnodeを取得し、`updateMatrixWorld(true)` 後の `matrixWorld` とworld位置を使います。名前は重複・変換され得るため、node indexとの対応を保持します。
- Blenderの典型的な変換は `B(x,y,z)=(x,-z,y)` です。ただし、追加のルート回転・移動、インポート変換がある場合はそれを含む変換行列を確認します。正面・左右・上方向を基準点で照合し、単純な軸入替えを無条件に使いません。
- glTFのlocal offsetは `inverse(rawNode.matrixWorld) × worldPoint` です。Blenderでは `inverse(armature.matrix_world @ pose_bone.matrix) × blenderWorldPoint` を使います。glTF bone localの3成分を直接Blender bone localへ渡しません。
- スケールが1以外、非一様スケール、鏡映、shearがある場合は、長さと半径の扱いを解決してから進めます。付属スクリプトは平行移動と回転だけの親行列に限定し、スケール等を拒否します。これを通すために元モデルへ勝手にTransform Applyしません。

## 配置式

太もものraw上脚位置を `P`、raw下脚位置を `Q` とします。

```text
capsule.offsetWorld = P + a (Q-P)
capsule.tailWorld   = P + b (Q-P)
```

半径は脚の太さと衣装との間隔から選びます。実例は `a=.10, b=.88, radius=.068m` です。カプセルの両端と半径を、左右それぞれの上脚nodeのlocal座標として登録します。

壁は選んだ中間点 `M` と裾側点 `E` から作ります。実例の3関節チェーンでは `M=joints[1]`、`E=joints[2]`（位置用末端）でした。骨数が違うモデルではこの添字を使い回さず、壁を必要とする区間を選びます。

```text
U = 正規化したモデルの上方向
O = 身体の中心軸上の点
r = normalize((M-O) - U dot(M-O,U))
t = normalize(E-M)
n = normalize(r - t dot(r,t))
T = (M+E)/2
C = T - n (R + h + c)
```

`n` は骨区間に垂直な外向き法線、`R` は壁球半径、`h` はその区間の衝突先端球半径、`c` は余裕です。球中心 `C` を内側へ置くことで、外側の表面が壁になります。点 `T` の先端球と壁との隙間は `c` です。球なので無限平面ではなく、区間全体で同じ隙間になるわけではありません。静止姿勢の全区間を別途検査します。

実例は `O=(0,0,0), U=(0,1,0), R=.45m, h=.016m, c=.012m` でした。原点が身体中心という前提を外すため、補助スクリプトは `O,U` を必須入力にしています。半径を変えるときは `C` も再計算します。中心を固定して球だけ膨らませると衣装を押し出します。

中心軸上の中間点、長さゼロの区間、放射方向と骨方向が平行で法線を決められない区間は自動計算できません。対象区間や外向き方向を見直します。

## 作用先と物理値

実例では8方向のチェーンに球10個を設けました。前後中央は同じworld中心の球を左右の上脚に1個ずつ、残りは対応する片脚に置き、各チェーン専用のグループにまとめます。同じ中心でも動くと両脚の球は分離します。競合・挟み込みを確認します。

実例の `abs(T.x)<.04m` なら両脚、それ以外はX正を左脚とする判定は、原点・向き・寸法に依存します。一般化した自動判定には使いません。スクリプトの `owners` へ、観察で確定した `left` / `right` を明示します。8方向や球10個は目標数ではありません。

実例の設定値です。別モデルへの既定値にはしません。

| 項目 | 根元の区間 | 裾側の区間 |
|---|---:|---:|
| stiffness | 2.2 | 1.2 |
| dragForce | .65 | .55 |
| hitRadius（m） | .012 | .016 |
| gravityPower | .06 | .06 |

gravityDirは既存値と座標系を確認して保持します。最後のjointは位置用なので、そのjointの物理値を変えても独立した区間は増えません。`h` は **MからEへ伸びる区間のhead joint** のhitRadiusに合わせます。

実例はcenterを省略してworld基準の慣性を残しました。腰をcenterにすると移動由来の揺れが弱くなる場合があります。既存centerを消すことも挙動変更なので案に明記し、対象チェーンにだけ適用します。

## 補助スクリプトの入力と実行

Python 3.10以降、標準ライブラリだけで実行できます。パスは利用環境に合わせて指定します。

```sh
python -B KIT/scripts/plan-skirt-colliders.py --input samples.json
python -B KIT/scripts/plan-skirt-colliders.py --input samples.json --output plan.json
python -B tests/skirt-planner-test.py
```

最初は診断JSONを標準出力へ返すだけです。`--output` を付けた場合だけ、新規JSONを排他的に作成します。既存ファイルを上書きしません。適用・エクスポート機能はありません。

入力例は架空の1チェーンです。左右脚の `upperWorld` は親行列の原点と一致させます。骨indexは採取元VRMのindexに置き換え、元VRMのSHA-256も実値にします。

```json
{
  "schemaVersion": 1,
  "sourceSha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "coordinateSystem": "gltf-world-y-up-m",
  "bodyAxis": {"origin": [0, 0, 0], "up": [0, 1, 0]},
  "parameters": {
    "capsuleStart": 0.1, "capsuleEnd": 0.88,
    "capsuleRadius": 0.068, "wallRadius": 0.45,
    "hitRadius": 0.016, "clearance": 0.012
  },
  "legs": {
    "left": {
      "node": 10, "upperWorld": [0.08, 1, 0], "lowerWorld": [0.08, 0.6, 0],
      "parentWorld": [[1,0,0,0.08],[0,1,0,1],[0,0,1,0],[0,0,0,1]]
    },
    "right": {
      "node": 20, "upperWorld": [-0.08, 1, 0], "lowerWorld": [-0.08, 0.6, 0],
      "parentWorld": [[1,0,0,-0.08],[0,1,0,1],[0,0,1,0],[0,0,0,1]]
    }
  },
  "chains": [
    {"id": "front", "midWorld": [0,0.9,0.15], "endWorld": [0,0.7,0.2], "owners": ["left","right"]}
  ]
}
```

`parentWorld` は **4行×4列、列ベクトルに左から掛ける行列** です。three.jsの `matrixWorld.elements` はcolumn-majorの平坦配列なので、入力行は `rows[r][c]=elements[c*4+r]` とします。点は `getWorldPosition(...).toArray()` から採取します。glTFのnode index、Blenderの骨名、chain idの対応表は別途保存し、ハッシュが変わったモデルにはそのまま適用しません。

出力の `colliders[].vrm` は追加候補のbone-local定義、`world` は配置検査用です。`groups[].colliders` は **この案のcolliders配列だけの0始まりindex** で、既存VRMのindexではありません。適用時に実際の追加先index／UUIDへ解決します。`chainBindings` はスカートの参照案であり、物理値・center・ストラップは変更しません。`wallDiagnostics` の法線と中心で前後左右を確認します。

入力キーの誤記、非有限値、負の半径、重複ID・owner、同じ左右node、退化した幾何、対応しない親原点等はエラーになります。スクリプトだけでは意味上の左右、骨階層、ウェイト、対象VRMと採取点の一致を証明できません。
