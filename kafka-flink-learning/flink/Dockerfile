FROM flink:2.2.0-scala_2.12@sha256:7ecfab9d5e8ec6987a248b32f6605b5fe9bcb7347aea0d7b1bc3976588408681

USER root

ADD https://repo1.maven.org/maven2/org/apache/flink/flink-sql-connector-kafka/5.0.0-2.2/flink-sql-connector-kafka-5.0.0-2.2.jar /opt/flink/lib/flink-sql-connector-kafka-5.0.0-2.2.jar

RUN chmod 0444 /opt/flink/lib/flink-sql-connector-kafka-5.0.0-2.2.jar \
    && echo "5605c691d11a501382c383fecba37a7a552467da5ab7ba904ef5d6f3d62c5616  /opt/flink/lib/flink-sql-connector-kafka-5.0.0-2.2.jar" | sha256sum -c -

USER flink
