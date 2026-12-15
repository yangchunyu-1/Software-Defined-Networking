package com.synx.delay;

import org.onlab.packet.BasePacket;
import org.onlab.packet.Deserializer;

/**
 * 负责人：丙（控制平面插件与展示层）—— 自定义主动探测协议载荷（PDU）。
 *
 * <p>二进制格式（共 20 字节，大端序）：
 * <pre>
 *   [0..3]   magic           (int,  固定值 0x53594E58 即 "SYNX"，防止误解析其他 0x88b5 帧)
 *   [4..7]   roundId         (int,  探测轮次编号，从 1 开始递增)
 *   [8..11]  packetId        (int,  本轮内探测包编号 1..K，与 802.1Q VLAN_VID 对齐)
 *   [12..19] sendTimestampNs (long, 发送时刻 System.nanoTime()，单位纳秒)
 * </pre>
 */
public class ProbePdu extends BasePacket {

    public static final int MAGIC = 0x53594E58;
    public static final int HEADER_LENGTH = 20;

    private final int roundId;
    private final int packetId;
    private final long sendTimestampNs;

    public ProbePdu(int roundId, int packetId, long sendTimestampNs) {
        this.roundId = roundId;
        this.packetId = packetId;
        this.sendTimestampNs = sendTimestampNs;
    }

    public int getRoundId() {
        return roundId;
    }

    public int getPacketId() {
        return packetId;
    }

    public long getSendTimestampNs() {
        return sendTimestampNs;
    }

    @Override
    public byte[] serialize() {
        // TODO(丙) 步骤 1：分配 ByteBuffer.allocate(HEADER_LENGTH)；
        // TODO(丙) 步骤 2：依次写入 putInt(MAGIC)、putInt(roundId)、putInt(packetId)、putLong(sendTimestampNs)；
        // TODO(丙) 步骤 3：返回 buffer.array()。
        throw new UnsupportedOperationException("TODO(丙): 实现 ProbePdu.serialize");
    }

    public static Deserializer<ProbePdu> deserializer() {
        // TODO(丙) 返回一个 Deserializer<ProbePdu> lambda：
        //   1. 检查 data != null && length >= HEADER_LENGTH，否则抛 DeserializationException；
        //   2. 用 ByteBuffer.wrap(data, offset, length) 读取 magic / roundId / packetId / sendTimestampNs；
        //   3. 校验 magic == MAGIC，不一致则抛 DeserializationException；
        //   4. 返回 new ProbePdu(roundId, packetId, sendTimestampNs)。
        throw new UnsupportedOperationException("TODO(丙): 实现 ProbePdu.deserializer");
    }
}
