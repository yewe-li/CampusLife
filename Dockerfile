FROM eclipse-temurin:21-jdk AS build
WORKDIR /app

# mvnw 需要 unzip 才会下载与固定 SHA-256 对应的 zip 发行包
RUN apt-get update && apt-get install -y --no-install-recommends unzip && rm -rf /var/lib/apt/lists/*

COPY .mvn/ .mvn/
COPY mvnw pom.xml ./
RUN chmod +x mvnw && ./mvnw -B -ntp dependency:go-offline

COPY src/ src/
RUN ./mvnw -B -ntp package -DskipTests

FROM eclipse-temurin:21-jre
WORKDIR /app

RUN groupadd --system app && useradd --system --gid app app
COPY --from=build /app/target/campuslife-1.0.0.jar app.jar
RUN chown app:app app.jar

USER app
EXPOSE 8080 8081

ENTRYPOINT ["java", "-jar", "/app/app.jar"]
