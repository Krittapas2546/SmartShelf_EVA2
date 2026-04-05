from pi5neo import Pi5Neo
import time

def loading_bar(neo):
    for i in range(neo.num_leds):
        neo.set_led_color(i, 0, 255, 0)
        neo.update_strip()
        time.sleep(0.2)
    neo.clear_strip()
    neo.update_strip()

def one_by_one(neo):
    for i in range(neo.num_leds):
        neo.clear_strip()
        neo.set_led_color(i, 255, 0, 0)
        neo.update_strip()
        time.sleep(1)
    neo.clear_strip()
    neo.update_strip()

def rainbow_cycle(neo, delay=0.1):
    colors = [
        (255, 0, 0),  # Red
        (255, 127, 0),  # Orange
        (255, 255, 0),  # Yellow
        (0, 255, 0),  # Green
        (0, 0, 255),  # Blue
        (75, 0, 130),  # Indigo
        (148, 0, 211)  # Violet
    ]
    for color in colors:
        neo.fill_strip(*color)
        neo.update_strip()
        time.sleep(delay)

if __name__ == "__main__":

    # Initialize the WS2812 strip with 18 leds and SPI channel 0, CE0
    neo = Pi5Neo('/dev/spidev0.0', 18, 800)
    time.sleep(2)
    while True:
        # neo.set_led_color(0, 255, 0, 0)

    #    one_by_one(neo)
       rainbow_cycle(neo)
    #    loading_bar(neo)