import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { Backtest } from "./pages/Backtest";
import { Data } from "./pages/Data";
import { Home } from "./pages/Home";
import { RunDetail } from "./pages/RunDetail";
import { Runs } from "./pages/Runs";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="data" element={<Data />} />
        <Route path="backtest" element={<Backtest />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:runId" element={<RunDetail />} />
        <Route path="*" element={<p>Page not found.</p>} />
      </Route>
    </Routes>
  );
}
