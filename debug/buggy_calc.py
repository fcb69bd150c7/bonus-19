def calc_points_v2_buggy(rub: int) -> int:
    if rub < 0:
        raise ValueError("Отказ: сумма меньше нуля")
    hundreds = rub // 100
    rem = rub % 100
    if rem > 50:
        hundreds += 1
    return hundreds * 3


if __name__ == "__main__":
    print("buggy(250) =", calc_points_v2_buggy(250))
    assert calc_points_v2_buggy(250) == 9
