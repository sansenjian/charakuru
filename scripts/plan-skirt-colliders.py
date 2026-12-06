#!/usr/bin/env python3
"""明示したworld点からVRM 1.0コライダー案を計算します。モデルは編集しません。"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

EPS = 1e-10
RIGID_TOL = 1e-5


def keys(obj, expected, label):
    if not isinstance(obj, dict) or set(obj) != set(expected.split()):
        raise ValueError(f"{label}: 必須キーは {expected} です（余分なキーも不可）。")


def number(value, label, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{label}: 有限の数値が必要です。")
    if minimum is not None and value < minimum or maximum is not None and value > maximum:
        raise ValueError(f"{label}: 範囲外です。")
    return float(value)


def vec(value, label):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(f"{label}: 3成分配列が必要です。")
    return [number(x, label) for x in value]


def add(a, b):
    return [x + y for x, y in zip(a, b)]


def sub(a, b):
    return [x - y for x, y in zip(a, b)]


def mul(a, s):
    return [x * s for x in a]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def cross(a, b):
    return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]


def unit(a, label):
    length = math.sqrt(dot(a, a))
    if not math.isfinite(length) or length < EPS:
        raise ValueError(f"{label}: 方向を決められない退化した幾何です。")
    return mul(a, 1 / length)


def matrix(value, label):
    if not isinstance(value, list) or len(value) != 4:
        raise ValueError(f"{label}: 4行×4列が必要です。")
    for row in value:
        if not isinstance(row, list) or len(row) != 4:
            raise ValueError(f"{label}: 4行×4列が必要です。")
        for x in row:
            number(x, label)
    if any(abs(x-y) > EPS for x, y in zip(value[3], [0, 0, 0, 1])):
        raise ValueError(f"{label}: affine行列ではありません。")
    cols = [[value[r][c] for r in range(3)] for c in range(3)]
    if any(abs(dot(cols[i], cols[j]) - int(i == j)) > RIGID_TOL
           for i in range(3) for j in range(3)) or abs(dot(cols[0], cross(cols[1], cols[2]))-1) > RIGID_TOL:
        raise ValueError(f"{label}: スケール・鏡映・shearは未対応です。")
    return value


def local_point(world, parent):
    # ほぼ単位スケールの丸め誤差も往復できるよう、転置近似でなく逆行列を使います。
    cols = [[parent[r][c] for r in range(3)] for c in range(3)]
    p = sub(world, [parent[r][3] for r in range(3)])
    cofactors = [cross(cols[1], cols[2]), cross(cols[2], cols[0]), cross(cols[0], cols[1])]
    det = dot(cols[0], cofactors[0])
    return [dot(p, row) / det for row in cofactors]


def build_plan(data):
    keys(data, "schemaVersion sourceSha256 coordinateSystem bodyAxis parameters legs chains", "input")
    if type(data["schemaVersion"]) is not int or data["schemaVersion"] != 1:
        raise ValueError("schemaVersionは整数1が必要です。")
    if not isinstance(data["sourceSha256"], str) or not re.fullmatch(r"[0-9a-fA-F]{64}", data["sourceSha256"]):
        raise ValueError("sourceSha256には採取元VRMのSHA-256を指定します。")
    if data["coordinateSystem"] != "gltf-world-y-up-m":
        raise ValueError("入力はメートル単位のglTF world座標にそろえてください。")
    keys(data["bodyAxis"], "origin up", "bodyAxis")
    origin = vec(data["bodyAxis"]["origin"], "bodyAxis.origin")
    up = unit(vec(data["bodyAxis"]["up"], "bodyAxis.up"), "bodyAxis.up")
    p = data["parameters"]
    keys(p, "capsuleStart capsuleEnd capsuleRadius wallRadius hitRadius clearance", "parameters")
    for k in p:
        number(p[k], k, 0)
    if not 0 <= p["capsuleStart"] < p["capsuleEnd"] <= 1:
        raise ValueError("capsuleStart < capsuleEnd、両方0〜1が必要です。")
    if p["capsuleRadius"] <= 0 or p["wallRadius"] <= 0:
        raise ValueError("コライダー半径は正数が必要です。")
    keys(data["legs"], "left right", "legs")
    legs = data["legs"]
    for side, leg in legs.items():
        keys(leg, "node upperWorld lowerWorld parentWorld", f"legs.{side}")
        if type(leg["node"]) is not int or leg["node"] < 0:
            raise ValueError("nodeは0以上のglTF node indexが必要です。")
        upper = vec(leg["upperWorld"], "upperWorld")
        lower = vec(leg["lowerWorld"], "lowerWorld")
        unit(sub(lower, upper), "太もも")
        m = matrix(leg["parentWorld"], "parentWorld")
        if math.dist(upper, [m[r][3] for r in range(3)]) > RIGID_TOL:
            raise ValueError("upperWorldと親nodeのworld原点が一致しません。")
    if legs["left"]["node"] == legs["right"]["node"]:
        raise ValueError("左右の親nodeが同じです。")
    if not isinstance(data["chains"], list) or not data["chains"]:
        raise ValueError("chainsには明示した対象が1つ以上必要です。")
    ids = set()
    for chain in data["chains"]:
        keys(chain, "id midWorld endWorld owners", "chain")
        if not isinstance(chain["id"], str) or not chain["id"].strip() or chain["id"] in ids:
            raise ValueError("chain idは空でない一意な文字列が必要です。")
        ids.add(chain["id"])
        owners = chain["owners"]
        if not isinstance(owners, list) or not 1 <= len(owners) <= 2 or any(s not in ("left", "right") for s in owners) or len(set(owners)) != len(owners):
            raise ValueError("ownersにはleft/rightを重複せず明示してください。")
        vec(chain["midWorld"], "midWorld")
        vec(chain["endWorld"], "endWorld")

    colliders, groups, bindings, diagnostics = [], [], [], []

    def collider(cid, owner, shape, offset, radius, tail=None):
        leg = legs[owner]
        local = {"offset": local_point(offset, leg["parentWorld"]), "radius": radius}
        world = {"offset": offset, "radius": radius}
        if tail is not None:
            local["tail"] = local_point(tail, leg["parentWorld"])
            world["tail"] = tail
        colliders.append({"id": cid, "owner": owner, "world": world,
                          "vrm": {"node": leg["node"], "shape": {shape: local}}})
        return len(colliders) - 1

    leg_indices = []
    for side in ("left", "right"):
        leg = legs[side]
        upper, lower = leg["upperWorld"], leg["lowerWorld"]
        d = sub(lower, upper)
        leg_indices.append(collider("capsule/"+side, side, "capsule",
                                    add(upper, mul(d, p["capsuleStart"])), p["capsuleRadius"],
                                    add(upper, mul(d, p["capsuleEnd"]))))
    groups.append({"id": "legs", "colliders": leg_indices})
    for chain in data["chains"]:
        mid, end = chain["midWorld"], chain["endWorld"]
        outward = sub(mid, origin)
        radial = unit(sub(outward, mul(up, dot(outward, up))), "放射方向")
        tangent = unit(sub(end, mid), "壁区間")
        normal = unit(sub(radial, mul(tangent, dot(radial, tangent))), "壁法線")
        target = mul(add(mid, end), 0.5)
        center = sub(target, mul(normal, p["wallRadius"] + p["hitRadius"] + p["clearance"]))
        gid = "wall/"+chain["id"]
        indices = [collider(gid+"/"+side, side, "sphere", center, p["wallRadius"])
                   for side in chain["owners"]]
        groups.append({"id": gid, "colliders": indices})
        bindings.append({"chainId": chain["id"], "groups": ["legs", gid]})
        diagnostics.append({"chainId": chain["id"], "targetWorld": target,
                            "normalWorld": normal, "centerWorld": center,
                            "targetSurfaceGap": math.dist(target, center)-p["wallRadius"]-p["hitRadius"]})
    result = {"schemaVersion": 1, "mode": "diagnostic-only", "sourceSha256": data["sourceSha256"],
              "coordinateSystem": data["coordinateSystem"], "parameters": dict(p),
              "groupIndexSpace": "plan-local-not-existing-vrm",
              "colliders": colliders, "groups": groups, "chainBindings": bindings,
              "wallDiagnostics": diagnostics,
              "limitations": ["モデル・左右・骨対応の実在検査は別途必要です。",
                              "物理値・center・ストラップ・既存データは変更しません。",
                              "球中心とグループ参照の案であり、貫通防止の保証ではありません。"]}
    # 大きすぎる数値から演算中に生じたInfinityも出力前に拒否します。
    json.dumps(result, allow_nan=False)
    return result


def unique_object(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"JSONキーが重複しています: {k}")
        obj[k] = v
    return obj


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="採取点・親行列・明示対応のJSON")
    parser.add_argument("--output", type=Path, help="任意の新規JSON。省略時は標準出力のみ")
    args = parser.parse_args(argv)
    try:
        raw = args.input.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_object)
        result = build_plan(data)
        result["inputSha256"] = hashlib.sha256(raw).hexdigest()
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
        else:
            print(payload, end="")
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        print(f"診断エラー: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
