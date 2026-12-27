# 数字电子技术基础 实验1-TTL与CMOS 报告（2025春）

## 74LS00 静态参数

我在报告中记录的测量结果为：

- 空载时 $U_{OH}=4.463\text{ V}$， $U_{OL}=0.1631\text{ V}$；
- 接入 $5100\Omega$ 上拉电阻时， $U_{OH}=3.1918\text{ V}$；
- 接入 $500\Omega$ 电阻时， $U_{OH}=0.3741\text{ V}$。

![TTL 与 CMOS 电平参数对照](image/2025春-实验1-TTL与CMOS-experiment-01-figure-07.png)

## TTL 与 CMOS 互连

TTL 驱动 CMOS 时，我在报告中测得 $U_{O1}$ 上升时间为 $18.20\text{ ns}$， $U_{O2}$ 上升时间为 $128.8\text{ ns}$。

![TTL 驱动 CMOS 的 UO1](image/2025春-实验1-TTL与CMOS-experiment-01-figure-13.png)

![TTL 驱动 CMOS 的 UO2](image/2025春-实验1-TTL与CMOS-experiment-01-figure-14.png)

CMOS 驱动 TTL 时，我在报告中测得 $U_{O1}$ 上升时间为 $156.2\text{ ns}$， $U_{O2}$ 上升时间为 $22.0\text{ ns}$。

![CMOS 驱动 TTL 的 UO1](image/2025春-实验1-TTL与CMOS-experiment-01-figure-15.png)

![CMOS 驱动 TTL 的 UO2](image/2025春-实验1-TTL与CMOS-experiment-01-figure-16.png)

## CD4007 逻辑门

第一组电路实现三输入与非，仅当 $A=D=I=1$ 时输出为 0；第二组电路实现三输入或非，仅当 $A=D=I=0$ 时输出为 1。

![CD4007 三输入与非电路](image/2025春-实验1-TTL与CMOS-experiment-01-figure-17.png)

![CD4007 三输入或非电路](image/2025春-实验1-TTL与CMOS-experiment-01-figure-18.png)

我最后在报告中用完整波形作了对照，并据此总结：本次条件下 TTL 电路的传输延迟比 CMOS 电路短。

![第一组完整波形](image/2025春-实验1-TTL与CMOS-experiment-01-figure-19.png)

![第二组完整波形](image/2025春-实验1-TTL与CMOS-experiment-01-figure-20.png)
