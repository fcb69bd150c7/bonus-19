def calc_points_v2_fixed(rub: int) -> int:
    if rub < 0:
        raise ValueError("Отказ: сумма меньше нуля")
    hundreds = rub // 100
    rem = rub % 100
    if rem >= 50:
        hundreds += 1
    return hundreds * 3


if __name__ == "__main__":
    assert calc_points_v2_fixed(250) == 9
    assert calc_points_v2_fixed(349) == 9
    print("fixed(250) =", calc_points_v2_fixed(250), "fixed(349) =", calc_points_v2_fixed(349))
