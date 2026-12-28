from rental import Desk

for sequence in [(7, 2), (2, 7, 7)]:
    desk = Desk()
    for days in sequence:
        print(days, desk.available("北库", days), desk.scans)
