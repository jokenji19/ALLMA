package org.allma.direct;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.ClipData;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.graphics.pdf.PdfRenderer;
import android.util.Base64;
import android.os.ParcelFileDescriptor;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.UUID;

/** Token-scoped camera and report URIs. The provider has no exported file browser. */
public final class DirectFiles extends ContentProvider {
    private static final String DIRECTORY = "allma-direct";

    private static File folder(Context context) {
        File dir = new File(context.getCacheDir(), DIRECTORY);
        if (!dir.isDirectory() && !dir.mkdirs() && !dir.isDirectory()) {
            throw new IllegalStateException("cache unavailable");
        }
        return dir;
    }

    public static String createName(String type) {
        return ("camera".equals(type) ? "camera-" : "percorso-")
                + UUID.randomUUID().toString() + ("camera".equals(type) ? ".jpg" : ".txt");
    }

    public static String pathFor(Context context, String name) {
        if (!valid(name)) throw new IllegalArgumentException("invalid attachment");
        return new File(folder(context), name).getAbsolutePath();
    }

    private static boolean valid(String name) {
        if (name == null) return false;
        String token = "[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}";
        return name.matches("camera-" + token + "\\.jpg|percorso-" + token + "\\.txt");
    }

    public static Uri uriFor(Context context, String name) {
        if (!valid(name)) throw new IllegalArgumentException("invalid attachment");
        return new Uri.Builder().scheme("content").authority(context.getPackageName() + ".directfiles")
                .appendPath(name).build();
    }

    public static Intent cameraIntent(Context context, String name) {
        Uri uri = uriFor(context, name);
        Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        intent.putExtra(MediaStore.EXTRA_OUTPUT, uri);
        intent.setClipData(ClipData.newRawUri("ALLMA", uri));
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        return intent;
    }

    public static String firstPdfPage(String privatePath) throws IOException {
        ParcelFileDescriptor fd = ParcelFileDescriptor.open(new File(privatePath),
                ParcelFileDescriptor.MODE_READ_ONLY);
        PdfRenderer renderer;
        try {
            renderer = new PdfRenderer(fd);
        } catch (IOException | RuntimeException error) {
            fd.close();
            throw error;
        }
        try (PdfRenderer document = renderer; PdfRenderer.Page page = document.openPage(0)) {
            double scale = 1360.0 / Math.max(page.getWidth(), page.getHeight());
            Bitmap bitmap = Bitmap.createBitmap(Math.max(1, (int) (scale * page.getWidth())),
                    Math.max(1, (int) (scale * page.getHeight())), Bitmap.Config.ARGB_8888);
            try {
                bitmap.eraseColor(Color.WHITE);
                page.render(bitmap, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY);
                ByteArrayOutputStream output = new ByteArrayOutputStream();
                if (!bitmap.compress(Bitmap.CompressFormat.JPEG, 90, output)) throw new IOException("Page unavailable");
                return Base64.encodeToString(output.toByteArray(), Base64.NO_WRAP);
            } finally { bitmap.recycle(); }
        }
    }

    private File file(Uri uri) {
        if (uri.getPathSegments().size() != 1) throw new IllegalArgumentException("invalid URI");
        return new File(pathFor(getContext(), uri.getLastPathSegment()));
    }

    @Override public boolean onCreate() { return true; }
    @Override public String getType(Uri uri) { return file(uri).getName().endsWith(".jpg") ? "image/jpeg" : "text/plain"; }

    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        File target = file(uri);
        if (!"r".equals(mode) && !target.getName().startsWith("camera-")) throw new FileNotFoundException();
        return ParcelFileDescriptor.open(target, ParcelFileDescriptor.parseMode(mode));
    }

    @Override public Cursor query(Uri uri, String[] columns, String selection, String[] args, String order) {
        File target = file(uri);
        String[] result = columns == null ? new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : columns;
        Object[] values = new Object[result.length];
        for (int i = 0; i < result.length; i++) {
            if (OpenableColumns.DISPLAY_NAME.equals(result[i])) values[i] = target.getName();
            if (OpenableColumns.SIZE.equals(result[i])) values[i] = target.length();
        }
        MatrixCursor cursor = new MatrixCursor(result);
        cursor.addRow(values);
        return cursor;
    }

    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String s, String[] a) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues v, String s, String[] a) { throw new UnsupportedOperationException(); }
}
