import "@fontsource-variable/figtree";
import "./styles.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { AdminLayout } from "./admin/AdminLayout";
import { ConversationsPage } from "./admin/ConversationsPage";
import { EvaluatePage } from "./admin/EvaluatePage";
import { SettingsPage } from "./admin/SettingsPage";
import { CustomersPage } from "./admin/CustomersPage";
import { InventoryPage } from "./admin/InventoryPage";
import { PaymentsPage } from "./admin/PaymentsPage";
import { OrdersPage } from "./admin/OrdersPage";
import { ProductsPage } from "./admin/ProductsPage";
import { ApiError } from "./api";
import { SHOW_INVENTORY } from "./features";
import { MyOrdersPage } from "./store/MyOrdersPage";
import { StorePage } from "./store/StorePage";
import { TrackingPage } from "./store/TrackingPage";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Reintentar solo fallos de red o del servidor, no un 401 o 404
      retry: (failures, error) => failures < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<StorePage />} />
          <Route path="/pedidos" element={<MyOrdersPage />} />
          <Route path="/pedido/:id" element={<TrackingPage />} />
          <Route path="/panel" element={<AdminLayout />}>
            <Route index element={<OrdersPage />} />
            <Route path="conversaciones" element={<ConversationsPage />} />
            <Route path="clientes" element={<CustomersPage />} />
            {SHOW_INVENTORY && <Route path="inventario" element={<InventoryPage />} />}
            <Route path="pagos" element={<PaymentsPage />} />
            <Route path="evaluar" element={<EvaluatePage />} />
            <Route path="configuracion" element={<SettingsPage />} />
            <Route path="productos" element={<ProductsPage />} />
            <Route path="*" element={<Navigate to="/panel" replace />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
