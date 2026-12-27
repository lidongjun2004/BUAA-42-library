# 电子设计基础训练 2024 春 Arduino 实验源码合集

> 原件说明：由 2024 春 Arduino 课堂实验原始 `.ino` 文件整理归位。其中 `4.29/3/3.ino` 为空模板（仅含空 `setup()` 与 `loop()`），不单独收录。

## 1. Arduino 基本实验（4 月 22 日）：13 号引脚 LED 周期闪烁

原文件：`4.22/1/1.ino`

```cpp
void setup() {
  pinMode(13, OUTPUT);
}

void loop() {
  digitalWrite(13, HIGH);
  delay(1000);
  digitalWrite(13, LOW);
  delay(1000);
}
```

## 2. Arduino 串口通信（4 月 29 日）

### 2.1 单字节接收与回显

原文件：`4.29/1/1.ino`

```cpp
char x = 0;

void setup() {
  Serial.begin(9600); // 波特率 9600
}

void loop() {
  if (Serial.available() > 0) {
    x = Serial.read();
    Serial.print("I have received:");
    Serial.println(x); // 输出并换行
  }
  delay(200);
}
```

### 2.2 缓冲区多字节拼接与回显

原文件：`4.29/2/2.ino`

```cpp
char x = 0;

void setup() {
  Serial.begin(9600); // 波特率 9600
}

void loop() {
  if (Serial.available() > 0) {
    String comData = "";
    while (Serial.available() > 0) {
      x = Serial.read();
      comData = comData + x;
    }
    Serial.print("I have received:");
    Serial.println(comData); // 输出并换行
  }
  delay(200);
}
```

说明：该实现按当前缓冲区已有字节拼接，未设置帧尾分隔符；串口分批到达时，一条完整消息可能被拆成多次输出。

## 3. Arduino 传感器实验（5 月 6 日）

### 3.1 DHT11 温湿度传感器读取

原文件：`5.6/1/1.ino`（数据引脚 D4，2 秒采样周期）

```cpp
#include "DHT.h"
#define DHTPIN 4
#define DHTTYPE DHT11

DHT dht(DHTPIN, DHTTYPE);

void setup() {
  Serial.begin(9600);
  Serial.println(F("DHT11 test!"));
  dht.begin();
}

void loop() {
  delay(2000);
  float i = millis();
  float h = dht.readHumidity();
  float t = dht.readTemperature();
  float j = millis();
  float k = j - i;
  Serial.print(F("Humidity: "));
  Serial.println(h);
  Serial.print(F("% Temperature: "));
  Serial.println(t);
}
```

说明：实际工程使用中建议增加 `isnan(h) || isnan(t)` 判空保护，原代码中变量 `k` 仅用于观察单次采样耗时。

### 3.2 TCS34725 I2C 颜色传感器读取与归一化

原文件：`5.6/2/2.ino`（积分时间 50 ms，增益 4×）

```cpp
#include <Adafruit_TCS34725.h>
#include <Wire.h>

Adafruit_TCS34725 tcs = Adafruit_TCS34725(
    TCS34725_INTEGRATIONTIME_50MS,
    TCS34725_GAIN_4X);

void setup() {
  Serial.begin(9600);
  if (tcs.begin()) {
    Serial.println("Found sensor");
  } else {
    Serial.println("No TCS34725 found ... check your connections");
  }
  tcs.setInterrupt(true);
}

void loop() {
  uint16_t clear, red, green, blue;
  tcs.getRawData(&red, &green, &blue, &clear);
  uint32_t sum = clear;
  float r, g, b;
  r = red;
  r /= sum;
  g = green;
  g /= sum;
  b = blue;
  b /= sum;
  r *= 256;
  g *= 256;
  b *= 256;
  Serial.print("red:");
  Serial.println((int)r);
  Serial.print("green:");
  Serial.println((int)g);
  Serial.print("blue:");
  Serial.println((int)b);
  delay(1000);
}
```

说明：实际使用建议增加 `clear == 0` 除零保护，避免全暗环境下输出异常值。
