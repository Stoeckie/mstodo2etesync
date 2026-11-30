import com.etebase.client.Account;
import com.etebase.client.Client;
import com.etebase.client.CollectionManager;
import com.etebase.client.FetchOptions;
import com.etebase.client.Item;
import com.etebase.client.ItemListResponse;
import com.etebase.client.ItemManager;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Reads every item of the EteSync lists whose name starts with a prefix with the etebase JVM library that Tasks.org
 * uses (the patched build of branch etesync-attachments-v2) and checks each attachment reference as the app does:
 * the item is there, its content decodes like EtebaseAttachments.fromItemContent, size and SHA-256 match.
 *
 *   java -cp etebase-jvm.jar:okhttp-3.12.1.jar:okio-1.15.0.jar ReadWithTasksLibrary.java SERVER USER PASSWORD_FILE PREFIX
 */
public class ReadWithTasksLibrary {
    static final byte[] HEADER = ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:+//IDN tasks.org//attachment//EN\r\n"
        + "BEGIN:X-TASKS-ATTACHMENT\r\nATTACH;ENCODING=BASE64;VALUE=BINARY:").getBytes(StandardCharsets.UTF_8);
    static final byte[] FOOTER = "\r\nEND:X-TASKS-ATTACHMENT\r\nEND:VCALENDAR\r\n".getBytes(StandardCharsets.UTF_8);
    static final Pattern REF = Pattern.compile(
        "ATTACH;VALUE=URI;(?:FMTTYPE=[^;]+;)?FILENAME=(\"[^\"]*\"|[^;]*);SIZE=(\\d+);X-TASKS-ID=([A-Za-z0-9_-]+);"
            + "X-TASKS-SHA256=([0-9a-f]{64}):x-etebase-item:([A-Za-z0-9_-]+)");

    static byte[] fromItemContent(byte[] content) {
        int start = indexOf(content, HEADER, 0);
        if (start < 0) return null;
        start += HEADER.length;
        int end = indexOf(content, FOOTER, start);
        if (end < 0) return null;
        try {
            ByteBuffer b = Base64.getMimeDecoder().decode(ByteBuffer.wrap(content, start, end - start));
            byte[] out = new byte[b.remaining()];
            b.get(out);
            return out;
        } catch (IllegalArgumentException e) {
            return null;
        }
    }

    static int indexOf(byte[] a, byte[] p, int from) {
        outer:
        for (int i = from; i <= a.length - p.length; i++) {
            for (int j = 0; j < p.length; j++) if (a[i + j] != p[j]) continue outer;
            return i;
        }
        return -1;
    }

    static String sha256(byte[] d) throws Exception {
        StringBuilder s = new StringBuilder();
        for (byte x : MessageDigest.getInstance("SHA-256").digest(d)) s.append(String.format("%02x", x));
        return s.toString();
    }

    public static void main(String[] args) throws Exception {
        String password = Files.readString(Path.of(args[2])).strip();
        Account account = Account.login(Client.create(new okhttp3.OkHttpClient(), args[0]), args[1], password);
        CollectionManager cm = account.getCollectionManager();
        int failures = 0;
        java.util.List<com.etebase.client.Collection> cols = new java.util.ArrayList<>();
        String cstoken = null;
        com.etebase.client.CollectionListResponse cpage;
        do {
            cpage = cm.list("etebase.vtodo", new FetchOptions().stoken(cstoken).limit(50));
            cols.addAll(java.util.Arrays.asList(cpage.getData()));
            cstoken = cpage.getStoken();
        } while (!cpage.isDone());
        for (com.etebase.client.Collection col : cols) {
            String name = col.getMeta().getName();
            if (name == null || !name.startsWith(args[3]) || col.isDeleted()) continue;
            ItemManager im = cm.getItemManager(col);
            Map<String, Item> items = new HashMap<>();
            String stoken = null;
            ItemListResponse page;
            do {
                page = im.list(new FetchOptions().stoken(stoken).limit(50));
                for (Item item : page.getData()) items.put(item.getUid(), item);
                stoken = page.getStoken();
            } while (!page.isDone());
            int tasks = 0, attachments = 0;
            for (Item item : items.values()) {
                if (item.isDeleted() || "org.tasks.attachment".equals(item.getMeta().getItemType())) continue;
                String vtodo;
                try {
                    vtodo = new String(item.getContent(), StandardCharsets.UTF_8);
                } catch (Exception e) {
                    System.out.println("  UNREADABLE task item " + item.getUid() + ": " + e.getMessage());
                    failures++;
                    continue;
                }
                tasks++;
                Matcher m = REF.matcher(vtodo.replace("\r\n ", ""));
                while (m.find()) {
                    attachments++;
                    Item a = items.get(m.group(5));
                    String result;
                    try {
                        byte[] data = a == null ? null : fromItemContent(a.getContent());
                        if (data == null) result = "MISSING or not an attachment";
                        else if (data.length != Long.parseLong(m.group(2))) result = "SIZE MISMATCH";
                        else if (!sha256(data).equals(m.group(4))) result = "SHA-256 MISMATCH";
                        else result = null;
                    } catch (Exception e) {
                        result = "ERROR " + e.getMessage();
                    }
                    if (result != null) {
                        failures++;
                        System.out.println("  " + name + ": " + m.group(1) + ": " + result);
                    }
                }
            }
            System.out.println(name + ": " + tasks + " task items read, " + attachments + " attachments verified");
        }
        System.out.println(failures == 0 ? "ALL OK" : failures + " FAILURE(S)");
        System.exit(failures == 0 ? 0 : 1);
    }
}
