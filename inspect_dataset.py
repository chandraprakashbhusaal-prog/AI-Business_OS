import csv 
with open("model.csv", "r", encoding="utf-8") as file:
    dataset = csv.DictReader(file)

    for row in dataset:
        print(row)