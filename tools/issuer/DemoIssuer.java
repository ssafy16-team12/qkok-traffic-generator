package com.team12.platform.common.security;

import java.net.URI;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.nio.file.attribute.PosixFilePermissions;
import java.sql.Connection;
import java.sql.DriverManager;
import java.time.Clock;
import java.time.Duration;
import java.util.Base64;
import java.util.HashSet;
import java.util.UUID;

import org.springframework.core.io.FileSystemResource;

import com.nimbusds.jose.JWSAlgorithm;
import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.KeyUse;
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;

/** 격리된 시연 서버 전용. 큐콕 bootJar의 패키지 내부 발급·검증 설정을 그대로 사용한다. */
public final class DemoIssuer {
    private static final Path HOME = Path.of(System.getProperty("user.home")).toAbsolutePath();
    private static final Path ROOT = HOME.resolve(".qkok-demo-issuer");
    private static final Path OUTPUT = HOME.resolve(".qkok-demo-cookies.tsv");
    private static final Duration TTL = Duration.ofMinutes(15);

    public static void main(String[] args) {
        try {
            require(args.length >= 2);
            String password = System.getenv("QKOK_DEMO_PGPASSWORD");
            String port = System.getenv().getOrDefault("QKOK_DEMO_PGPORT", "5432");
            require(password != null && !password.isBlank() && port.matches("[0-9]{1,5}"));
            require(Integer.parseInt(port) > 0 && Integer.parseInt(port) <= 65535);
            String url = "jdbc:postgresql://127.0.0.1:" + port
                + "/qkok_demo?connectTimeout=5&socketTimeout=30&currentSchema=pg_catalog";
            try (var db = DriverManager.getConnection(url, "qkok_seed", password)) {
                db.setReadOnly(true);
                db.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
                db.setAutoCommit(false);
                UUID instance = checkDatabase(db);
                if (args.length == 2 && args[0].equals("init")) {
                    init(instance, origin(args[1]));
                    System.out.println("시연 전용 설정 생성 완료");
                } else {
                    require(args.length == 3 && args[0].equals("issue"));
                    int count = Integer.parseInt(args[2]);
                    require(count >= 1 && count <= 10000);
                    issue(db, instance, args[1], count);
                    System.out.println("발급 및 재검증 완료 | " + count + "명 | 수명 15분");
                }
            }
        } catch (Exception failure) {
            System.err.println("중단 | init HTTPS출처 또는 issue 회차 인원, 격리 DB·파일 권한·기존 출력·시연 계정을 확인하세요.");
            System.exit(2);
        }
    }

    private static void require(boolean valid) {
        if (!valid) {
            throw new IllegalArgumentException();
        }
    }

    private static String origin(String text) {
        URI uri = URI.create(text);
        require(uri.getHost() != null && uri.getHost().matches("[a-z][a-z0-9.-]*")
            && uri.getPort() != 0 && uri.getPort() <= 65535
            && text.equals("https://" + uri.getHost() + (uri.getPort() == -1 ? "" : ":" + uri.getPort())));
        return text;
    }

    private static UUID checkDatabase(Connection db) throws Exception {
        String sql = """
            SELECT instance FROM qkok_rehearsal.marker, pg_roles
            WHERE id AND current_database()='qkok_demo' AND current_user='qkok_seed'
              AND session_user=current_user AND rolname=current_user
              AND NOT rolsuper AND NOT rolcreatedb AND NOT rolcreaterole AND NOT rolbypassrls
              AND NOT has_schema_privilege('qkok_rehearsal','CREATE')
              AND NOT has_table_privilege('qkok_rehearsal.marker','INSERT,UPDATE,DELETE,TRUNCATE')
              AND NOT has_table_privilege('public.users','UPDATE,DELETE,TRUNCATE')
              AND NOT has_table_privilege('qkok_rehearsal.actors','UPDATE,DELETE,TRUNCATE')
            """;
        try (var stmt = db.createStatement(); var rows = stmt.executeQuery(sql)) {
            require(rows.next());
            return rows.getObject(1, UUID.class);
        }
    }

    private static void save(String name, String text) throws Exception {
        var file = Files.createFile(ROOT.resolve(name),
            PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")));
        Files.writeString(file, text, StandardOpenOption.WRITE);
    }

    private static Path checked(String name) throws Exception {
        Path path = ROOT.resolve(name);
        require(Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)
            && Files.getOwner(path).equals(Files.getOwner(ROOT))
            && Files.getPosixFilePermissions(path).equals(PosixFilePermissions.fromString("rw-------")));
        return path;
    }

    private static void init(UUID instance, String server) throws Exception {
        require(ROOT.toString().matches("/[a-zA-Z0-9_./-]+"));
        String kid = "qkok-demo-" + UUID.randomUUID();
        var key = new RSAKeyGenerator(3072).keyID(kid).keyUse(KeyUse.SIGNATURE)
            .algorithm(JWSAlgorithm.RS256).generate();
        Files.createDirectory(ROOT, PosixFilePermissions.asFileAttribute(
            PosixFilePermissions.fromString("rwx------")));
        save("private.pem", "-----BEGIN PRIVATE KEY-----\n"
            + Base64.getMimeEncoder(64, new byte[]{10}).encodeToString(key.toPrivateKey().getEncoded())
            + "\n-----END PRIVATE KEY-----\n");
        save("public.json", new JWKSet(key.toPublicJWK()).toString());
        save("verify.properties", """
            qkok.auth.jwt.enabled=true
            qkok.auth.jwt.issuer=qkok-demo-%s
            qkok.auth.jwt.audience=qkok-demo
            qkok.auth.jwt.public-keys=%s
            qkok.auth.jwt.max-lifetime=15m
            """.formatted(instance, ROOT.resolve("public.json").toUri()));
        save("api-sign.properties", """
            qkok.auth.google.enabled=true
            qkok.auth.google.callback-uri=%s/login/oauth2/code/google
            qkok.auth.jwt.issuance.private-key=%s
            qkok.auth.jwt.issuance.key-id=%s
            qkok.auth.jwt.issuance.lifetime=15m
            """.formatted(server, ROOT.resolve("private.pem").toUri(), kid));
        save("binding", instance + "\n" + server + "\n" + kid + "\n");
    }

    private static void issue(Connection db, UUID instance, String take, int count) throws Exception {
        require(Files.isDirectory(ROOT, LinkOption.NOFOLLOW_LINKS)
            && Files.getOwner(ROOT).equals(Files.getOwner(HOME))
            && Files.getPosixFilePermissions(ROOT).equals(PosixFilePermissions.fromString("rwx------")));
        var binding = Files.readAllLines(checked("binding"));
        require(binding.size() == 3 && binding.get(0).equals(instance.toString())
            && binding.get(2).startsWith("qkok-demo-"));
        String server = origin(binding.get(1));
        var settings = new JwtVerificationConfiguration.Settings("qkok-demo-" + instance, "qkok-demo",
            new FileSystemResource(checked("public.json")), TTL, Duration.ofSeconds(5));
        var signing = new JwtIssuanceConfiguration.Settings(new FileSystemResource(checked("private.pem")),
            binding.get(2), TTL);
        var issuer = new JwtIssuanceConfiguration().serviceJwtIssuer(signing, settings);
        var verifier = new JwtVerifier(JwtVerificationConfiguration.decoder(settings.publicKeys()),
            settings, Clock.systemUTC());

        String sql = """
            SELECT r.id,a.ordinal,u.id
            FROM qkok_rehearsal.takes t JOIN public.chat_rooms r ON r.id=t.room_id
            CROSS JOIN qkok_rehearsal.actors a JOIN public.users u ON u.id=a.user_id
            WHERE t.name=? AND r.status IN ('SCHEDULED','LIVE') AND a.ordinal BETWEEN 1 AND ?
              AND u.provider='google' AND u.provider_subject='qkok-demo:v1:'||a.ordinal
              AND NOT EXISTS (SELECT 1 FROM public.chat_rooms h WHERE h.host_id=u.id)
            ORDER BY a.ordinal
            """;
        var ids = new HashSet<Long>();
        var batch = new StringBuilder();
        try (var stmt = db.prepareStatement(sql)) {
            stmt.setString(1, take);
            stmt.setInt(2, count);
            try (var rows = stmt.executeQuery()) {
                while (rows.next()) {
                    long id = rows.getLong(3);
                    require(rows.getInt(2) == ids.size() + 1 && ids.add(id));
                    if (ids.size() == 1) {
                        batch.append(server).append('\t').append(rows.getLong(1)).append('\n');
                    }
                    var cookie = issuer.issueCookie(id);
                    var principal = verifier.verify(cookie.getValue());
                    require(principal.userId() == id && cookie.getName().equals("__Host-qkok-access"));
                    batch.append(id).append('\t').append(principal.expiresAt().getEpochSecond())
                        .append('\t').append(cookie.getValue()).append('\n');
                }
            }
        }
        require(ids.size() == count);
        Path temp = Files.createTempFile(ROOT, "batch", ".tmp");
        try {
            Files.writeString(temp, batch);
            Files.createLink(OUTPUT, temp);
        } finally {
            Files.deleteIfExists(temp);
        }
    }
}
