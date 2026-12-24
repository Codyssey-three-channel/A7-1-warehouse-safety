import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_pallet_confusion import corners, count

PALLET = corners(0.3, 0.5, 0.4, 0.2)
CRATE = corners(0.8, 0.5, 0.2, 0.2)


class CountTest(unittest.TestCase):
    def test_pallet_called_a_crate_is_counted_once(self) -> None:
        got = count([("wood_crate", CRATE)], [PALLET], [("wood_crate", CRATE), ("wood_crate", PALLET), ("wood_crate", corners(0.3, 0.5, 0.38, 0.2))])
        self.assertEqual(got, {"pallets": 1, "crates": 1, "crates_missed": 0, "pallet_as_wood_crate": 1, "pallet_as_cardboard_box": 0})

    def test_crate_standing_on_a_pallet_is_not_a_mistake(self) -> None:
        crate = corners(0.3, 0.5, 0.2, 0.15)
        got = count([("wood_crate", crate)], [PALLET], [("wood_crate", crate)])
        self.assertEqual((got["pallet_as_wood_crate"], got["crates_missed"]), (0, 0))

    def test_missed_crate_and_other_things(self) -> None:
        got = count([("wood_crate", CRATE), ("person", PALLET)], [PALLET], [("person", PALLET), ("cardboard_box", PALLET)])
        self.assertEqual((got["crates_missed"], got["pallet_as_wood_crate"], got["pallet_as_cardboard_box"]), (1, 0, 1))


if __name__ == "__main__":
    unittest.main()
