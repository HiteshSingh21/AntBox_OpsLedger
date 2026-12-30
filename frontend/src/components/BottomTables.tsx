"use client";

import * as React from "react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { OrderRecord, RefundRecord } from "@/lib/api";

interface BottomTablesProps {
  orders: OrderRecord[];
  refunds: RefundRecord[];
}

export function BottomTables({ orders, refunds }: BottomTablesProps) {
  const [tab, setTab] = React.useState("orders");

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle>Operations Ledger</CardTitle>
      </CardHeader>
      <CardContent className="pt-3">
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList>
            <TabsTrigger value="orders">Orders Table ({orders.length})</TabsTrigger>
            <TabsTrigger value="refunds">Refund History ({refunds.length})</TabsTrigger>
          </TabsList>

          <TabsContent value="orders">
            <div className="max-h-80 overflow-y-auto rounded-md border border-slate-200">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Order ID</TableHead>
                    <TableHead>Tier</TableHead>
                    <TableHead>Region</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Amount</TableHead>
                    <TableHead>Flags</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {orders.map((order) => (
                    <TableRow key={order.order_id}>
                      <TableCell className="font-mono font-semibold text-slate-900">
                        {order.order_id}
                      </TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            order.customer_tier === "Enterprise"
                              ? "info"
                              : order.customer_tier === "Gold"
                              ? "warning"
                              : "secondary"
                          }
                        >
                          {order.customer_tier ?? "—"}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono text-[11px]">{order.region ?? "—"}</TableCell>
                      <TableCell>
                        <Badge
                          variant={
                            order.status === "refunded"
                              ? "success"
                              : order.status === "cancelled"
                              ? "outline"
                              : "secondary"
                          }
                        >
                          {order.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono tabular-nums">
                        {order.amount} {order.currency}
                      </TableCell>
                      <TableCell>
                        <div className="flex flex-wrap gap-1">
                          {order.is_defective && <Badge variant="warning">Defective</Badge>}
                          {order.fraud_flagged && <Badge variant="destructive">Fraud Flagged</Badge>}
                          {!order.is_defective && !order.fraud_flagged && (
                            <span className="text-slate-400">—</span>
                          )}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                  {orders.length === 0 && (
                    <TableRow>
                      <TableCell colSpan={6} className="py-6 text-center text-slate-400">
                        No orders loaded.
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            </div>
          </TabsContent>

          <TabsContent value="refunds">
            <div className="max-h-80 overflow-y-auto rounded-md border border-slate-200">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Refund ID</TableHead>
                    <TableHead>Order ID</TableHead>
                    <TableHead>Amount</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Approval ID</TableHead>
                    <TableHead>Idempotency Key</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {refunds.map((refund) => (
                    <TableRow key={refund.refund_id}>
                      <TableCell className="font-mono font-semibold text-slate-900">
                        {refund.refund_id}
                      </TableCell>
                      <TableCell className="font-mono">{refund.order_id}</TableCell>
                      <TableCell className="font-mono tabular-nums">${refund.amount}</TableCell>
                      <TableCell>
                        <Badge variant={refund.status === "completed" ? "success" : "secondary"}>
                          {refund.status}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono text-[11px]">
                        {refund.approval_id ?? "—"}
                      </TableCell>
                      <TableCell className="font-mono text-[11px] text-slate-500">
                        {refund.idempotency_key ?? "—"}
                      </TableCell>
                    </TableRow>
                  ))}
                  {refunds.length === 0 && (
                    <TableRow>
                      <TableCell colSpan={6} className="py-6 text-center text-slate-400">
                        No refunds recorded yet.
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            </div>
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
}
