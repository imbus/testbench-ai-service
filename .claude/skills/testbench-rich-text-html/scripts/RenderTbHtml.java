import java.awt.Dimension;
import java.awt.Graphics2D;
import java.awt.image.BufferedImage;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import javax.imageio.ImageIO;
import javax.swing.JEditorPane;
import javax.swing.SwingUtilities;

/**
 * Renders an HTML file the way the TestBench client shows a rich-text field: with the Sferyx
 * HTML editor (Swing), not a browser. Writes a PNG.
 *
 * <p>Usage: java -cp <sferyx.jar>;<dir of this class> RenderTbHtml in.html out.png [width]
 *
 * <p>Run without -Djava.awt.headless=true: the Sferyx editor needs a display.
 */
public class RenderTbHtml {
    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            System.err.println("usage: RenderTbHtml in.html out.png [width]");
            System.exit(2);
        }
        String html = new String(Files.readAllBytes(Paths.get(args[0])), StandardCharsets.UTF_8);
        File out = new File(args[1]);
        int width = args.length > 2 ? Integer.parseInt(args[2]) : 700;

        SwingUtilities.invokeAndWait(() -> {
            try {
                sferyx.administration.editors.HTMLEditor editor =
                        new sferyx.administration.editors.HTMLEditor();
                editor.setContent(html);
                JEditorPane pane = editor.getInternalJEditorPane();
                pane.setSize(new Dimension(width, Integer.MAX_VALUE / 2));
                Dimension preferred = pane.getPreferredSize();
                int height = Math.max(40, preferred.height);
                pane.setSize(width, height);
                BufferedImage image = new BufferedImage(width, height, BufferedImage.TYPE_INT_RGB);
                Graphics2D g = image.createGraphics();
                pane.paint(g);
                g.dispose();
                ImageIO.write(image, "png", out);
            } catch (Exception e) {
                throw new RuntimeException(e);
            }
        });
        System.out.println("wrote " + out.getAbsolutePath());
        System.exit(0);
    }
}
