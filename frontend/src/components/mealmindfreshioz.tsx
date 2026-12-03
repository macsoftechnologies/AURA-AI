import { useEffect, useState } from "react";

const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

export type RecommendedProduct = {
    id: string;
    name: string;
    category?: string | null;
    pack_size?: string | null;
    price?: number | string | null;
    image_url?: string | null;
    reason: string;
    url: string;
};

export function FreshiozProductCards({
    products,
}: {
    products?: RecommendedProduct[];
}) {
    if (!products || products.length === 0) return null;

    return (
        <div
            style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(210px, 1fr))",
                gap: 12,
                marginTop: 14,
            }}
        >
            {products.map((prod) => (
                <a
                    key={prod.id}
                    href={prod.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    style={{
                        display: "flex",
                        flexDirection: "column",
                        gap: 6,
                        padding: 12,
                        borderRadius: 12,
                        border: "1px solid #e2e8f0",
                        background: "#ffffff",
                        boxShadow: "0 2px 8px rgba(15, 23, 42, 0.06)",
                        textDecoration: "none",
                        color: "#0f172a",
                        cursor: "pointer",
                    }}
                >
                    {prod.image_url && (
                        <img
                            src={prod.image_url}
                            alt={prod.name}
                            style={{
                                width: "100%",
                                height: 110,
                                objectFit: "cover",
                                borderRadius: 8,
                                background: "#f8fafc",
                            }}
                        />
                    )}
                    <div style={{ fontWeight: 600, fontSize: 14, color: "#0f172a" }}>
                        {prod.name}
                    </div>
                    {(prod.pack_size || prod.price) && (
                        <div style={{ fontSize: 12, color: "#475569", fontWeight: 500 }}>
                            {prod.pack_size}
                            {prod.pack_size && prod.price ? " · " : ""}
                            {prod.price ? `₹${prod.price}` : ""}
                        </div>
                    )}
                    <div style={{ fontSize: 12, color: "#64748b", lineHeight: 1.4 }}>
                        {prod.reason}
                    </div>
                    <div
                        style={{
                            marginTop: "auto",
                            paddingTop: 6,
                            fontSize: 12,
                            fontWeight: 600,
                            color: "#16a34a",
                        }}
                    >
                        Buy on Freshioz →
                    </div>
                </a>
            ))}
        </div>
    );
}

export function MealMindConnector({
    tokenKey,
    compact = false,
}: {
    tokenKey: string;
    compact?: boolean;
}) {
    const [connected, setConnected] = useState(false);
    const [open, setOpen] = useState(false);
    const [email, setEmail] = useState("");
    const [password, setPassword] = useState("");
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState("");

    useEffect(() => {
        const token = localStorage.getItem(tokenKey);
        if (!token) return;

        fetch(`${API_URL}/api/mealmind/status`, {
            headers: { Authorization: `Bearer ${token}` },
        })
            .then((res) => (res.ok ? res.json() : null))
            .then((data) => {
                if (data?.connected) setConnected(true);
            })
            .catch(() => { });
    }, [tokenKey]);

    const handleConnect = async (e: React.FormEvent) => {
        e.preventDefault();
        const token = localStorage.getItem(tokenKey);
        if (!token) {
            setError("Please log in to AURA first.");
            return;
        }

        setLoading(true);
        setError("");
        try {
            const res = await fetch(`${API_URL}/api/mealmind/connect`, {
                method: "POST",
                headers: {
                    "Content-Type": "application/json",
                    Authorization: `Bearer ${token}`,
                },
                body: JSON.stringify({ email, password }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                throw new Error(data?.detail || "Failed to connect MealMind.");
            }
            setConnected(true);
            setOpen(false);
            setPassword("");
        } catch (err) {
            setError(err instanceof Error ? err.message : "Connection failed.");
        } finally {
            setLoading(false);
        }
    };

    return (
        <>
            <button
                type="button"
                onClick={() => setOpen(true)}
                title="Connect MealMind"
                style={{
                    width: "100%",
                    padding: compact ? "8px" : "8px 12px",
                    marginBottom: 8,
                    borderRadius: 10,
                    border: "1px solid rgba(255,255,255,0.16)",
                    background: connected ? "rgba(74, 222, 128, 0.14)" : "transparent",
                    color: connected ? "#4ade80" : "inherit",
                    fontSize: 12,
                    fontWeight: 600,
                    cursor: "pointer",
                }}
            >
                {compact
                    ? connected
                        ? "MM ✓"
                        : "MM"
                    : connected
                        ? "MealMind Synced ✓"
                        : "Connect MealMind"}
            </button>

            {open && (
                <div
                    style={{
                        position: "fixed",
                        inset: 0,
                        background: "rgba(0,0,0,0.65)",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        zIndex: 100,
                    }}
                >
                    <form
                        onSubmit={handleConnect}
                        style={{
                            width: "100%",
                            maxWidth: 380,
                            padding: 20,
                            borderRadius: 14,
                            background: "#16181d",
                            border: "1px solid rgba(255,255,255,0.14)",
                            display: "flex",
                            flexDirection: "column",
                            gap: 12,
                        }}
                    >
                        <div style={{ fontWeight: 700, fontSize: 16 }}>
                            Connect Your MealMind Account
                        </div>
                        <div style={{ fontSize: 12, opacity: 0.75 }}>
                            Sign in with your MealMind credentials to sync your health profile
                            and diet plan into AURA.
                        </div>
                        <input
                            type="email"
                            required
                            placeholder="MealMind Email"
                            value={email}
                            onChange={(e) => setEmail(e.target.value)}
                            style={{ padding: 10, borderRadius: 8 }}
                        />
                        <input
                            type="password"
                            required
                            placeholder="MealMind Password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            style={{ padding: 10, borderRadius: 8 }}
                        />
                        {error && (
                            <div style={{ color: "#f87171", fontSize: 12 }}>{error}</div>
                        )}
                        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
                            <button
                                type="button"
                                onClick={() => setOpen(false)}
                                style={{ padding: "8px 14px", borderRadius: 8 }}
                            >
                                Cancel
                            </button>
                            <button
                                type="submit"
                                disabled={loading}
                                style={{ padding: "8px 14px", borderRadius: 8, fontWeight: 600 }}
                            >
                                {loading ? "Syncing..." : "Sync Now"}
                            </button>
                        </div>
                    </form>
                </div>
            )}
        </>
    );
}