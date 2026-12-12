"""First-party schematic warning symbols. No source images are traced."""
from PIL import Image, ImageDraw, ImageFont

LABELS = ("OIL","CHARGE","BRAKE","ENGINE","TPMS","ABS","AIRBAG","COOLANT","EPS","ESC","SEATBELT","FUEL")
RED = {"OIL","CHARGE","BRAKE","SEATBELT"}
NEGATIVES = ("MASTER","WASHER","SQUARE","ARROW")


def glyph(label, variant=0):
    canvas = Image.new("RGB", (112,112), (12,12,12))
    pen = ImageDraw.Draw(canvas)
    color = (253,46,34) if label in RED else (255,194,26)
    width = (4,6,8,5,7,9)[variant % 6]

    def line(points, stroke=width):
        pen.line(points, fill=color, width=stroke, joint="curve")

    def box(bounds):
        pen.rectangle(bounds, outline=color, width=width)

    def dot(bounds):
        pen.ellipse(bounds, fill=color)

    def arc(bounds, start, stop):
        pen.arc(bounds,start,stop,fill=color,width=width)

    def mark(x,y,length):
        line([(x,y),(x,y+length)])
        dot((x-width//2,y+length+6,x+width//2,y+length+6+width))

    def text(value, point, size):
        pen.text(point, value, fill=color, font=ImageFont.load_default(size=size), anchor="mm",
                 stroke_width=1 if variant % 2 else 0)

    if label=="CHARGE":
        box((19,35,93,83))
        for x in (31,68):
            pen.rectangle((x,27,x+13,35),fill=color)
        line([(30,57),(46,57)])
        line([(65,57),(81,57)])
        line([(73,49),(73,65)])
    elif label=="TPMS":
        if variant % 3:
            line([(26,27),(19,45),(17,61),(24,79),(36,88),(76,88),(88,79),(95,61),(93,45),(86,27)])
        else:
            arc((18,17,94,92),-29,209)
            line([(38,86),(74,86)])
        for x in range(38,80,12):
            line([(x,85),(x,92)],max(3,width//2))
        mark(56,38,24)
    elif label in {"ABS","BRAKE"}:
        if label=="BRAKE" or variant%3:
            pen.ellipse((27,25,85,87),outline=color,width=width)
            arc((15,26,97,87),140,220)
            arc((15,26,97,87),-40,40)
        if label=="ABS":
            text("ABS",(56,55),24 if variant%3 else 31)
        else:
            mark(56,39,20)
    elif label=="ENGINE":
        if variant>=16:
            # Variants with an integral or separated top cap and stepped block.
            pen.line([(20,49),(32,49),(43,39),(70,39),(80,48),(94,48),
                      (91,68),(80,70),(72,84),(47,84),(36,75),(21,75),(20,49)],
                     fill=color,width=width,joint="curve")
            if variant%2:
                line([(50,39),(50,29),(64,29)])
            else:
                line([(50,29),(65,29)])
        elif variant%4:
            line([(23,47),(36,47),(43,36),(76,36),(76,45),(91,45),(91,79),(44,79),(35,69),
                  (23,69),(23,47)])
            line([(48,28),(68,28)])
            line([(12,45),(12,70)])
            line([(12,58),(22,58)])
        else:
            text("CHECK",(56,45),23)
            text("ENGINE",(56,67),22)
    elif label=="OIL":
        if variant>=16:
            # Compact can, curved handle and a detached drop.
            line([(26,52),(43,50),(49,42),(64,41),(72,54),(94,46),
                  (85,60),(71,73),(46,83),(34,75),(26,52)])
            arc((13,42,39,69),70,290)
            dot((83,72,94,85))
        else:
            line([(28,49),(62,49),(91,38),(78,61),(64,80),(33,80),(28,49),(15,45),(15,63),(29,69)])
            line([(36,40),(55,40)])
            line([(46,39),(46,49)])
            dot((89,60,99,73))
    elif label=="AIRBAG":
        dot((28,23,45,40))
        line([(30,44),(38,63),(60,68),(71,84)])
        line([(20,46),(25,74),(52,84)])
        pen.ellipse((59,36,87,63),outline=color,width=width)
    elif label=="COOLANT":
        line([(45,69),(45,28),(53,23),(60,28),(60,68)])
        dot((42,62,63,82))
        for y in (40,50,60):
            line([(65,y),(74,y)],max(2,width//2))
        line([(22,88),(32,84),(42,88),(52,84),(62,88),(72,84),(83,88),(93,84)])
    elif label=="EPS":
        pen.ellipse((20,27,77,84),outline=color,width=width)
        line([(23,52),(49,59),(74,52)])
        line([(49,59),(49,82)])
        mark(91,40,23)
    elif label=="ESC":
        line([(25,47),(34,34),(70,34),(82,47),(85,62),(22,62),(25,47)])
        line([(30,61),(30,70)])
        line([(75,61),(75,70)])
        for x in (36,62):
            line([(x,72),(x+8,78),(x,85),(x+8,92)],max(3,width-1))
    elif label=="SEATBELT":
        dot((39,20,54,35))
        line([(38,40),(54,49),(59,67),(78,78),(84,90)])
        line([(24,44),(31,73),(53,86),(67,86)])
        line([(64,34),(37,69)],max(4,width+1))
    elif label=="FUEL":
        if variant%4:
            box((28,28,63,86))
            box((35,35,56,53))
            line([(65,51),(75,51),(75,77),(83,80),(89,72),(89,45),(81,36)])
            line([(24,86),(68,86)])
        else:
            text("LOW",(56,43),20)
            text("FUEL",(56,68),24)
    elif label=="MASTER":
        line([(56,20),(94,86),(18,86),(56,20)])
        mark(56,46,15)
    elif label=="WASHER":
        line([(18,60),(29,82),(83,82),(94,60)])
        for x in (32,56,80):
            dot((x-3,33,x+3,39))
            dot((x-3,49,x+3,55))
    elif label=="SQUARE":
        box((25,26,87,87))
    elif label=="ARROW":
        line([(24,56),(87,56),(66,36)])
        line([(87,56),(66,76)])
    else:
        raise ValueError(label)
    return canvas

