import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.util.Arrays;

public final class FunnyRunner {
    private static Object parse(String text, Class<?> type) {
        if (type == int.class) {
            return Integer.valueOf(text);
        }
        if (type == ImmutableIntArray.class && text.startsWith("[") && text.endsWith("]")) {
            String body = text.substring(1, text.length() - 1).trim();
            String[] parts = body.isEmpty() ? new String[0] : body.split(",", -1);
            int[] values = new int[parts.length];
            for (int i = 0; i < parts.length; i++) {
                values[i] = Integer.parseInt(parts[i].trim());
            }
            return ImmutableIntArray.copyOf(values);
        }
        throw new IllegalArgumentException("expected int or [int,...], got " + text);
    }

    public static void main(String[] args) {
        try {
            if (args.length < 2) {
                throw new IllegalArgumentException("usage: FunnyRunner Class function [args...]");
            }
            Class<?> module = Class.forName(args[0]);
            Method selected = null;
            for (Method method : module.getDeclaredMethods()) {
                if (method.getName().equals(args[1]) && Modifier.isStatic(method.getModifiers())) {
                    selected = method;
                    break;
                }
            }
            if (selected == null) {
                throw new IllegalArgumentException("unknown function: " + args[1]);
            }
            Class<?>[] types = selected.getParameterTypes();
            if (types.length != args.length - 2) {
                throw new IllegalArgumentException("wrong argument count: expected " + types.length);
            }
            Object[] values = new Object[types.length];
            for (int i = 0; i < types.length; i++) {
                values[i] = parse(args[i + 2], types[i]);
            }
            Object result = selected.invoke(null, values);
            System.out.println(result instanceof int[] ? Arrays.toString((int[]) result) : result);
        } catch (InvocationTargetException error) {
            Throwable cause = error.getCause();
            System.err.println(cause.getClass().getName() + ": " + cause.getMessage());
            System.exit(2);
        } catch (Exception error) {
            System.err.println(error.getClass().getName() + ": " + error.getMessage());
            System.exit(1);
        }
    }
}
