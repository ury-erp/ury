<template>
  <div class="mx-auto p-6 mb-16 relative" style="font-family: var(--s)">
    <!-- Alert Modal div start-->
    <div
      v-if="this.showModal"
      class="fixed inset-0 z-10 overflow-y-auto"
      style="background: rgba(13, 13, 15, 0.2)"
    >
      <div class="flex items-center justify-center">
        <div class="w-full rounded-lg p-6 md:max-w-md" style="background: var(--panel); border: 1px solid var(--hair); box-shadow: 0 8px 30px rgba(0,0,0,.12)">
          <p
            class="block text-start text-xl font-medium"
            style="color: var(--t1)"
          >
            <span
              class="w-3 h-3 rounded-full inline-block me-1"
              style="background: var(--rd)"
            ></span>
            {{ __("Not Permitted") }}
          </p>
          <hr style="border-color: var(--hair)" />

          <p class="text-start text-xl mt-6 font-medium" style="color: var(--t2)">
            {{ __("Log in to access this page.") }}
          </p>

          <div class="flex justify">
            <button
              @click="
                this.showModal = false;
                this.redirectToLogin();
              "
              class="mt-8 rounded px-3 py-2"
              style="background: var(--ac); color: #fff"
            >
              {{ __("Login") }}
            </button>
          </div>
        </div>
      </div>
    </div>
    <!-- Alert Modal div end-->

    <div v-if="kot.filter(k => k.production === production).length === 0 && !loadingKots" class="text-center py-10 text-xl" style="color: var(--t3)">
      {{ __("No active orders for {0}", production) }}
    </div>

    <div
      class="grid grid-cols-1 gap-6 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
    >
      <div v-for="kot in this.kot" :key="kot.name">
        <div
          :class="[kot.color]"
          class="inline-block gap-4 p-3 rounded-lg border w-90 h-auto masonry-item"
          style="margin-top: 28px; border-color: var(--hair2)"
          v-if="!kot.showDiv && kot.production === production"
        >
          <div class="w-64 check">
            <div
              :class="[{ hidden: !kot.isRotated }]"
              @click="rotateCard(kot)"
              class="absolute inset-0 z-50 opacity-90 rounded-lg flex flex-col justify-center items-center"
              style="background: var(--panel)"
            >
              <button
                @click="serveOrder(kot)"
                :class="[{ hidden: !kot.isRotated }]"
                class="py-2 px-6 rounded-md transition duration-300 ease-in-out"
                style="background: var(--ac); color: #fff; font-family: var(--s); font-size: 12.5px; font-weight: 550"
              >
                {{ __("Serve") }}
              </button>
            </div>

            
              <!-- Serve Button -->

              <!-- Card Header: Table Name and Order Number -->
              <div class="flex justify-between items-start gap-2" @click="rotateCard(kot)">
                <div class="text-sm flex-1 min-w-0" style="font-family: var(--s)">
                  <span
                    v-if="kot.tableortakeaway !== 'Takeaway'"
                    class="text-sm font-medium"
                    style="color: var(--t2)"
                    >{{ __("Table") }}
                  </span>
                  <span class="font-semibold" style="color: var(--t1)">
                    {{ kot.tableortakeaway === "Takeaway" ? __("Takeaway") : kot.tableortakeaway }}
                    <span class="text-sm font-medium" style="color: var(--t2)"
                      >( {{ kot.user }} )</span
                    ></span
                  ><br />
                  <span v-if="kot.is_aggregator" class="text-sm font-medium" style="color: var(--t2)">{{ __("Aggregator") }}</span>
                  <span v-if="kot.is_aggregator" class="ms-2 font-semibold" style="color: var(--t1)"
                    >{{ kot.customer_name }}
                  </span><br v-if="kot.is_aggregator" />
                  <span v-if="kot.is_aggregator" class="text-sm font-medium" style="color: var(--t2)">{{ __("Aggregator ID") }}</span>
                  <span v-if="kot.is_aggregator" class="ms-2 font-semibold" style="color: var(--t1)"
                    >{{ kot.aggregator_id }}
                  </span><br v-if="kot.is_aggregator"/>
                  <span class="text-sm font-medium" style="color: var(--t2)">{{ __("Order") }}</span>
                  <span class="ms-2 font-semibold" style="color: var(--t1); font-family: var(--m)"
                    >{{ this.daily_order_number ? kot.order_no : kot.invoice.slice(-4) }}

                  </span>
                  <span
                    class="ms-2 font-semibold"
                    style="color: var(--t1)"
                    v-if="
                      kot.type === 'Partially cancelled' ||
                      kot.type === 'Cancelled'
                    "
                  >
                    ( {{ __(kot.type) }} )</span
                  >
                </div>
                <div
                  :class="kot.timecolor"
                  dir="ltr" class="font-semibold text-2xl leading-8 whitespace-nowrap shrink-0 ms-2"
                  style="font-family: var(--m); font-variant-numeric: tabular-nums"
                >
                  {{ kot.timeRemaining }}
                </div>
              </div>
              <div
                v-if="kot.type === 'Duplicate'"
                class="font-medium"
                style="color: var(--rd); font-family: var(--s)"
              >
                ( {{ __("Duplicate KOT ( CHECK WITH CAPTAIN )") }} )
              </div>
              <div v-show="kot.comments" class="font-medium" style="color: var(--t2); font-family: var(--s)">
                ( {{ kot.comments }} )
              </div>
              <div></div>
              <div>
                <div
                  class="font-semibold justify-between items-center mt-2"
                  v-for="kotitem in sortedKotItems(kot)"
                  :key="kotitem.name"
                  style="font-family: var(--s); font-size: 12.5px"
                >
                  <div
                    @click="
                      () => {
                        toggleItemStrikeThrough(kotitem, kot);
                      }
                    "
                    :class="{
                      'line-through': kotitem.striked,
                    }"
                    :style="{ color: kotitem.striked ? 'var(--gr)' : 'var(--t1)' }"
                    class="flex font-semibold justify-between items-center"
                  >
                    <div>
                      <span class="ms-2">{{
                        kotitem.item_name
                      }}<span v-show="kotitem.indicate_course" class="text-sm ms-1" style="color: var(--t3)"> ( {{kotitem.course}} )</span>
                      </span
                      ><br />
                      <span
                        class="ms-2"
                        v-if="
                          kot.type === 'Partially cancelled' ||
                          kot.type === 'Cancelled'
                        "
                        >[{{ __("Old Qty = {0}", kotitem.quantity) }}]</span
                      >
                    </div>
                    <div>
                      <span
                        data-testid="kot-item-status"
                        class="ms-2 px-1.5 py-0.5 rounded text-xs font-semibold"
                        :style="itemStatusStyle(kotitem.state)"
                        >{{ itemStatusLabel(kotitem.state) }}</span
                      >
                      <span dir="ltr" class="ms-2 inline-block" style="font-family: var(--m); font-variant-numeric: tabular-nums">{{ kotitem.qty }}</span>
                    </div>
                  </div>
                  <div>
                    <p
                      v-show="kotitem.comments"
                      class="ms-2 font-medium"
                      style="color: var(--t2)"
                    >
                      {{ kotitem.comments }}
                    </p>
                    <!-- Cancellation disposition: return-to-stock vs waste -->
                    <div
                      v-if="Number(kotitem.cancelled_qty) > 0 && (!kotitem.disposition || kotitem.disposition === 'Pending')"
                      class="ms-2 mt-1 flex gap-2"
                      @click.stop
                    >
                      <span
                        v-if="!can_clear_cancelled"
                        data-testid="manager-note"
                        class="text-sm font-medium"
                        style="color: var(--t2)"
                        >{{ __("A manager must clear this") }}</span
                      >
                      <template v-else-if="kotitem.askDisposition">
                        <span
                          data-testid="disposition-question"
                          class="text-sm font-medium"
                          style="color: var(--t1)"
                          >{{ dispositionQuestion(kotitem) }}</span
                        >
                        <button
                          data-testid="disposition-yes"
                          :disabled="kotitem.savingDisposition"
                          @click="resolveDisposition(kot, kotitem)"
                          class="px-3 py-1 rounded text-xs font-semibold"
                          style="background: var(--ac); color: #fff"
                        >
                          {{ __("Yes") }}
                        </button>
                        <button
                          data-testid="disposition-no"
                          :disabled="kotitem.savingDisposition"
                          @click="askDisposition(kotitem, null)"
                          class="px-3 py-1 rounded border text-xs font-semibold"
                          style="border-color: var(--hair2); color: var(--t1)"
                        >
                          {{ __("No") }}
                        </button>
                      </template>
                      <template v-else>
                        <span class="text-sm font-medium" style="color: var(--t2)">{{ __("Disposition:") }}</span>
                        <button
                          @click="askDisposition(kotitem, 'return_to_stock')"
                          class="px-2 py-1 rounded text-xs font-semibold"
                          style="background: var(--gr); color: #fff"
                        >
                          {{ __("Return to Stock") }}
                        </button>
                        <button
                          @click="askDisposition(kotitem, 'waste')"
                          class="px-2 py-1 rounded text-xs font-semibold"
                          style="background: var(--rd); color: #fff"
                        >
                          {{ __("Mark as Wasted") }}
                        </button>
                      </template>
                    </div>
                    <div
                      v-else-if="kotitem.disposition && kotitem.disposition !== 'Pending'"
                      class="ms-2 mt-1 text-sm font-medium"
                      style="color: var(--t2)"
                    >
                      ( {{ __("Disposition: {0}", __(kotitem.disposition)) }} )
                    </div>
                    <hr class="my-1 mt-2" style="border-color: var(--hair)" />
                  </div>
                </div>
              </div>
            
          </div>
          <!-- You can add more item/quantity pairs here as needed -->
        </div>
      </div>
    </div>

    <!-- Audio Alert Message -->
    <div
      v-if="showAudioAlertMessage"
      class="absolute top-1 left-1/2 transform -translate-x-1/2 p-2 font-bold text-2xl text-center"
      style="color: var(--rd)"
    >
      {{ __("Audio notifications disabled. Click anywhere to enable.") }}
    </div>

    <!-- KOT Delay Error Alert Banner -->
    <div
      v-if="showKotErrorAlert && kotErrorAlert"
      class="fixed top-0 inset-x-0 mx-auto p-4 z-40 flex justify-between items-center"
      style="background: var(--rd-t); border-bottom: 3px solid var(--rd)"
    >
      <div class="flex items-center gap-3">
        <div class="flex-shrink-0">
          <span class="text-3xl">⚠️</span>
        </div>
        <div class="flex-1">
          <p class="font-bold" style="color: var(--rd)">{{ __("Order Delayed") }}</p>
          <p class="text-sm mt-1" style="color: var(--rd)">
            <span v-if="!daily_order_number">{{ __("Invoice: {0}", kotErrorAlert.invoice.slice(-4)) }}</span>
            <span v-else>{{ __("Order #: {0}", kotErrorAlert.order_no) }}</span>
            | {{ __("Table: {0}", kotErrorAlert.tableortakeaway) }} | {{ __("Time: {0}", kotErrorAlert.timestamp) }}
          </p>
        </div>
      </div>
      <button
        @click="hideKotErrorAlert"
        class="ms-4 font-bold text-xl flex-shrink-0"
        style="color: var(--rd)"
      >
        ✕
      </button>
    </div>

    <div
      v-if="statusMessage"
      :class="[
        'fixed',
        'bottom-10',
        'end-10',
        'p-4',
        'rounded',
        'text-white',
        {
          'bg-[var(--gr)]': isOnline,
          'bg-[var(--rd)]': !isOnline,
        },
      ]"
      @transitionend="handleTransitionEnd"
    >
      {{ statusMessage }}
    </div>
  </div>
</template>

<script>
import { FrappeApp } from "frappe-js-sdk";
import Masonry from "masonry-layout";
import io from "socket.io-client";
import { t, isRTL } from "../i18n";

let host = window.location.hostname;
let port = window.location.port;
let protocol = window.location.protocol;
let url = port ? `${protocol}//${host}:${port}` : `${protocol}//${host}`;
window.globalSiteName = '';
// Same semantics as POS badges: queued=red, preparing=amber, ready=info(blue), served=green.
const ITEM_STATUS = {
  QUEUED: { label: "Queued", bg: "var(--rd-t)", fg: "var(--rd)", bd: "var(--rd-b)" },
  IN_PREPARATION: { label: "Preparing", bg: "var(--am-t)", fg: "var(--am)", bd: "var(--am-b)" },
  READY: { label: "Ready", bg: "#EAF2FB", fg: "#1D5FA8", bd: "#C3D9F0" },
  SERVED: { label: "Served", bg: "var(--gr-t)", fg: "var(--gr)", bd: "var(--gr-b)" },
};
let socket; 

async function fetchAndSetSiteName() {
    try {
        const response = await fetch('/api/method/ury.ury.api.ury_kot_display.get_site_name', {
            method: 'GET',
            headers: {
                'Content-Type': 'application/json'
            }
        });
        const data = await response.json();
        window.globalSiteName = data.message.site_name;
        // console.log('Global Site Name:', window.globalSiteName);
    } catch (error) {
        console.error('Failed to fetch site name:', error);
    }
}

async function initializeSocket() {
    await fetchAndSetSiteName();
    if (window.globalSiteName) {
        let site = window.globalSiteName;
        let site_url = `${url}/${site}`;
        socket = io(site_url,{ withCredentials: true });
        console.log("socket == >",socket)
        socket.on('connect_error', (err) => {
            console.error("Socket connection error:", err);
        }); 
        socket.on('connect', () => {
            console.log('Socket connected:', socket.connected);
        });
    } else {
        console.error('Site name is not set. Socket cannot be initialized.');
    }
}

initializeSocket(); // Initialize the socket after fetching the site name


const frappe = new FrappeApp(url);
export default {
  // inject: ["$auth", "$socket"],
  props: ["production"],
  data() {
    return {
      kot: [],
      masonry: null,
      call: frappe.call(),
      branch: "",
      kot_channel: "",
      kot_error_channel: "",
      clickedItems: new Set(),
      struckThroughItems: {},
      loggeduser: "",
      showModal: false,
      kot_alert_time: "",
      showAudioAlertMessage: false,
      audio_alert: 0,
      isOnline: navigator.onLine,
      statusMessage: "",
      daily_order_number:0,
      can_clear_cancelled: false,
      loadingKots: true,
      kotErrorAlert: null,
      showKotErrorAlert: false
    };
  },
  methods: {
    playAlertSound(path) {
      var currentDomain = window.location.origin;
      var audio_path = currentDomain + path;
      const audio = new Audio(audio_path);
      audio.play();
    },
    auth() {
      return new Promise((resolve, reject) => {
        const auth = frappe.auth();
        auth
          .getLoggedInUser()
          .then((user) => {
            this.loggeduser = user;
            resolve();
          })
          .catch((error) => {
            console.error(error);
            reject(error);
          });
      });
    },
    fetchKOT() {
      return new Promise((resolve, reject) => {
        try {
          this.call
            .get("ury.ury.api.ury_kot_display.kot_list", { production: this.production })
            .then((result) => {
              console.log(result,"..............result")
              this.branch = result.message.Branch;
              this.kot_alert_time = result.message.kot_alert_time;
              this.audio_alert = result.message.audio_alert;
              this.daily_order_number = result.message.daily_order_number;
              this.can_clear_cancelled = Boolean(result.message.can_clear_cancelled);
              this.kot_channel = `kot_update_${this.branch}_${this.production}`;
              this.kot_error_channel = `kot_error_${this.branch}_${this.production}`;
              this.kot = result.message.KOT;
              this.loadingKots = false;
              this.updateQtyColorTable();
              this.updateTimeRemaining();
              this.masonryLoading();
              resolve();
            })
            .catch((error) => {
              console.error(error);
              this.loadingKots = false;
              reject(error);
            });
        } catch (error) {
          this.loadingKots = false;
          reject(error);
        }
      });
    },
    itemStatusLabel(state) {
      return t(ITEM_STATUS[state || "QUEUED"]?.label || "Queued");
    },
    itemStatusStyle(state) {
      const s = ITEM_STATUS[state || "QUEUED"] || ITEM_STATUS.QUEUED;
      return { background: s.bg, color: s.fg, border: `1px solid ${s.bd}` };
    },
    isCancelTicket(kot) {
      return kot.type === "Cancelled" || kot.type === "Partially cancelled";
    },
    rotateCard(kot) {
      // A cancel ticket cannot be served; its item buttons clear it.
      if (this.isCancelTicket(kot)) return;
      this.masonryLoading();
      kot.isRotated = !kot.isRotated;
    },
    async serveOrder(kot) {
      const now = new Date();
      this.currentTime = now.toLocaleTimeString();

      const genIdempotencyKey = () => {
        if (window.crypto && window.crypto.randomUUID) {
          return window.crypto.randomUUID();
        }
        // Fallback for non-secure contexts where crypto.randomUUID is
        // unavailable: still unique enough for a single client action.
        return `${kot.name}-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      };

      try {
        // Drive every KOT item through the real execution-service lifecycle
        // (READY, then SERVED) so the recipe snapshot / stock-authority
        // trigger actually fires. Both transitions are idempotent server-side
        // (a repeated call with a fresh idempotency_key on an item already at
        // or past the target state is a no-op), so it's safe to call
        // mark_item_ready unconditionally even for items a chef already
        // marked ready via the Captain app.
        for (const kotitem of kot.kot_items || []) {
          await this.call.post(
            "ury.ury.api.ury_kot_item_execution_service.mark_item_ready",
            {
              kot_item: kotitem.name,
              idempotency_key: genIdempotencyKey(),
            }
          );
          await this.call.post(
            "ury.ury.api.ury_kot_item_execution_service.serve_item_execution",
            {
              kot_item: kotitem.name,
              idempotency_key: genIdempotencyKey(),
            }
          );
        }
      } catch (error) {
        console.error("Failed to serve KOT via execution service", error);
        // Race condition: the KOT was cancelled (or partially cancelled)
        // between load and this click. The execution service rejects the
        // serve; surface it and remove the now-stale card instead of
        // leaving an orphaned "Serve"-able order on screen.
        alert(error?.message || t("This KOT has been cancelled and cannot be served."));
        kot.showDiv = true;
        this.removeAllItemsFromLocalStorage(kot);
        this.masonryLoading();
        return;
      }

      // Legacy KOT-level bookkeeping (order_status/start_time_serv/
      // production_time) kept as a compatibility shim for consumers that
      // still read those fields directly, now that the execution service
      // above is the source of truth for production/stock-deduction.
      this.call
        .post("ury.ury.api.ury_kot_display.serve_kot", {
          name: kot.name,
          time: this.currentTime,
        })
        .then((result) => {
          // kot.isHidden = !kot.isHidden;
          kot.showDiv = !kot.showDiv;
          // this.showDiv = false;

          this.removeAllItemsFromLocalStorage(kot);
          this.masonryLoading();
        })
        .catch((error) => {
          console.error(error);
          // Race condition: the KOT was cancelled between load and this
          // click. The backend rejects the serve; remove the now-stale
          // card instead of leaving an orphaned "Serve"-able order.
          alert(error?.message || t("This KOT has been cancelled and cannot be served."));
          kot.showDiv = true;
          this.removeAllItemsFromLocalStorage(kot);
          this.masonryLoading();
        });
    },

    askDisposition(kotitem, disposition) {
      kotitem.askDisposition = disposition;
      this.masonryLoading();
    },
    dispositionQuestion(kotitem) {
      const question =
        kotitem.askDisposition === "return_to_stock"
          ? "Return {0} x {1} to stock?"
          : "Mark {0} x {1} as wasted?";
      return t(question, kotitem.cancelled_qty, kotitem.item_name);
    },
    // The SDK's own message is generic; Frappe sends the reason separately.
    serverMessage(error) {
      try {
        const [first] = JSON.parse(error._server_messages);
        const html = JSON.parse(first).message;
        return new DOMParser().parseFromString(html, "text/html").body.textContent;
      } catch {
        return error?.message;
      }
    },
    resolveDisposition(kot, kotitem) {
      const disposition = kotitem.askDisposition;
      kotitem.savingDisposition = true;
      this.call
        .post("ury.ury.api.ury_kot_cancellation_service.resolve_cancellation_disposition", {
          kot: kot.name,
          item_row_name: kotitem.name,
          disposition: disposition,
          qty: kotitem.cancelled_qty,
        })
        .then((result) => {
          kotitem.disposition = disposition === "return_to_stock" ? "Returned to Stock" : "Wasted";
          if (result.message?.kot_closed) {
            kot.showDiv = true;
            this.removeAllItemsFromLocalStorage(kot);
          }
        })
        .catch((error) => {
          console.error(error);
          alert(this.serverMessage(error) || t("Failed to resolve item disposition."));
        })
        .finally(() => {
          kotitem.savingDisposition = false;
          this.askDisposition(kotitem, null);
        });
    },
    async orderDelayNotify(kot) {
      const now = new Date();
      this.currentTime = now.toLocaleTimeString();

      this.call
        .post(
          "ury.ury.api.ury_kot_notification.order_delay_notification",
          {
            id: kot.name,
          }
        )
        .then((result) => {
          // console.log("call backed ", result);
        })
        .catch((error) => console.error(error));
    },
    toggleItemStrikeThrough(kotitem, kot) {
      kotitem.striked = !kotitem.striked;
      localStorage.setItem(
        `${kot.name}_${kotitem.name}_strike`,
        JSON.stringify(kotitem.striked)
      );
    },

    updateColorandTable(kot, restaurant_table, type, table_takeaway, custom_merged_tables) {
      if (restaurant_table === undefined) {
        kot.tableortakeaway = "Takeaway";
      } else {
        if (table_takeaway == 1) {
          kot.tableortakeaway = "Takeaway";
        } else {
          let label = restaurant_table;
          if (custom_merged_tables) {
            const partners = custom_merged_tables
              .split(",")
              .map((name) => name.trim())
              .filter(Boolean);
            if (partners.length) {
              label = [restaurant_table, ...partners].join(" + ");
            }
          }
          kot.tableortakeaway = label;
        }
      }
      if (type == "Order Modified") {
        kot.color = "bg-[var(--am-t)] border-[var(--am-b)]";
      } else if (type == "Partially cancelled" || type == "Cancelled") {
        kot.color = "bg-[var(--rd-t)] border-[var(--rd-b)]";
      } else if (restaurant_table === undefined || table_takeaway == 1) {
        kot.color = "bg-[var(--ac-t)] border-[var(--ac-b)]";
      } else {
        kot.color = "bg-[var(--panel)]";
      }
      console.log(type,".............type")
    },
    updateQtyColorTable() {
      this.kot.forEach((kot) => {
        console.log(kot,"kot............")
        this.updateColorandTable(
          kot,
          kot.restaurant_table,
          kot.type,
          kot.table_takeaway,
          kot.custom_merged_tables
        );

        kot.kot_items.forEach((kotitem) => {
          const savedState = localStorage.getItem(
            `${kot.name}_${kotitem.name}_strike`
          );
          if (savedState) {
            kotitem.striked = JSON.parse(savedState);
          }
          this.calculateQty(
            kotitem,
            kotitem.quantity,
            kot.type,
            kotitem.cancelled_qty
          );
        });
      });
    },
    calculateQty(kotitem, qty, type, cancelled_qty) {
      // quantity / cancelled_qty are Float fields on URY KOT Items (older
      // payloads may still carry strings) and cancelled_qty is null/absent on rows that never recorded it, so coerce
      // explicitly instead of relying on implicit JS arithmetic (-> NaN).
      const toNum = (v) => {
        const n = parseFloat(v);
        return Number.isFinite(n) ? n : 0;
      };
      const total = toNum(qty);
      kotitem.qty = total;
      if (type == "Partially cancelled" || type == "Cancelled") {
        // Round to the 9 decimal places the Float column stores, which
        // removes binary subtraction residue (0.3 - 0.1) without cutting data.
        kotitem.qty = Math.round((total - toNum(cancelled_qty)) * 1e9) / 1e9;
      }
    },
    removeAllItemsFromLocalStorage(kot) {
      // Get all keys in local storage
      const keys = Object.keys(localStorage);
      // Remove keys that start with `${kot.name}_`
      keys.forEach((key) => {
        if (key.startsWith(`${kot.name}_`)) {
          localStorage.removeItem(key);
        }
      });
    },

    updateTimeRemaining() {
      // console.log("update time", this.kot_channel);
      this.kot.forEach((kot) => {
        const { totalMinutes, label } = this.calculateTimeRemaining(kot.time);
        kot.timeRemaining = label;

        if (
          totalMinutes === this.kot_alert_time &&
          kot.type !== "Cancelled" &&
          kot.type !== "Partially cancelled"
        ) {
          this.orderDelayNotify(kot);
        }
        if (totalMinutes >= this.kot_alert_time) {
          kot.timecolor = "text-[var(--rd)]";
        } else {
          kot.timecolor = "text-[var(--t1)]";
        }
      });
    },
    // `targetTime` is the KOT's creation time ("HH:MM:SS"), always in the
    // past. This returns how long ago that was ("elapsed"), never a
    // countdown — the KDS shows how long an order has been sitting, and
    // flips to red once that elapsed time reaches `kot_alert_time` minutes.
    calculateTimeRemaining(targetTime) {
      if (!targetTime) return { totalMinutes: 0, label: "0:00" };
      const currentTime = new Date();
      const cleanTime = String(targetTime).split(".")[0];
      const [targetHours, targetMinutes, targetSeconds] = cleanTime
        .split(":")
        .map((num) => Number(num) || 0);
      let targetDate = new Date(
        currentTime.getFullYear(),
        currentTime.getMonth(),
        currentTime.getDate(),
        targetHours,
        targetMinutes,
        targetSeconds
      );

      // The creation time is always in the past. If placing it on today's
      // date makes it look more than 12 hours in the future, the KOT was
      // actually created yesterday (e.g. just before midnight) — roll the
      // date back a day so elapsed time stays correct across the boundary.
      if (targetDate.getTime() - currentTime.getTime() > 12 * 60 * 60 * 1000) {
        targetDate.setDate(targetDate.getDate() - 1);
      }

      // Elapsed time since creation. Clamp at 0 defensively (e.g. clock
      // skew) so a not-yet-overdue KOT never renders a negative value.
      const elapsedMs = Math.max(
        0,
        currentTime.getTime() - targetDate.getTime()
      );
      const totalMinutes = Math.floor(elapsedMs / 60000);
      const hoursElapsed = Math.floor(totalMinutes / 60);
      const minutesElapsed = totalMinutes % 60;
      const formattedMinutes = String(minutesElapsed).padStart(2, "0");

      // Once overdue, prefix with "+" so "overdue by" is unambiguous at a
      // glance from the plain elapsed reading below the alert threshold —
      // the existing red text colour reinforces this further.
      const isOverdue = this.kot_alert_time && totalMinutes >= this.kot_alert_time;
      const label = isOverdue
        ? `+${hoursElapsed}:${formattedMinutes}`
        : `${hoursElapsed}:${formattedMinutes}`;

      return { totalMinutes, label };
    },
    fetchkotwithmasonry() {
      return this.fetchKOT().then(() => {
        this.masonryLoading();
      });
    },
    redirectToLogin() {
      var currentDomain = window.location.origin;
      window.location.href =
        currentDomain + "/login?redirect-to=mosaic/" + this.production;
    },
    masonryLoading() {
      this.$nextTick(() => {
        this.masonry = new Masonry(this.$el.querySelector(".grid"), {
          itemSelector: ".masonry-item",
          gutter: 28,
          isOriginLeft: !isRTL,

          // Other Masonry options can be added here
        });
        this.masonry.layout();
      });
    },
    hideAudioAlertMessage() {
      this.showAudioAlertMessage = false;
    },
    hideKotErrorAlert() {
      this.showKotErrorAlert = false;
      this.kotErrorAlert = null;
    },
    handleOnline() {
      this.isOnline = true;
      this.setStatusMessage(t("You are online"));
      this.hideStatusMessageAfterDelay();
      this.fetchKOT().then(() => {
        this.masonryLoading();
      });
    },
    handleOffline() {
      this.isOnline = false;
      this.setStatusMessage(t("You are Offline"));
    },
    setStatusMessage(message) {
      this.statusMessage = message;
    },
    hideStatusMessageAfterDelay() {
      setTimeout(() => {
        this.statusMessage = "";
      }, 3000);
    },
    handleTransitionEnd() {
      if (!this.isOnline) {
        // Reset the status message after transition end
        this.setStatusMessage("");
      }
    },
  },
  mounted() {
    window.addEventListener("online", this.handleOnline);
    window.addEventListener("offline", this.handleOffline);
    document.addEventListener("click", this.hideAudioAlertMessage);
    const self = this;
    window.addEventListener("resize", this.masonryLoading);
    this.masonryLoading();

    this.auth()
      .then(() => {
        self.fetchKOT().then(() => {
          if (this.audio_alert === 1) {
            this.showAudioAlertMessage = true;
          }
          socket.on(this.kot_channel, (doc) => {
            // Events without a ticket (e.g. table change) only need a reload
            if (!doc.kot) {
              this.fetchKOT().then(() => this.masonryLoading());
              return;
            }
            if (this.audio_alert === 1) {
              this.playAlertSound(doc.audio_file);
            }
            let kottime = localStorage.getItem("kot_time");
            if (doc.last_kot_time !== null) {
              if (doc.last_kot_time !== kottime) {
                this.fetchKOT().then(() => {
                  this.masonryLoading();
                });
              }
            }
            this.kot.unshift(doc.kot);
            this.masonryLoading();
            this.updateQtyColorTable();
            this.updateTimeRemaining();
            setTimeout(()=>{
              // Reload so the original ticket shows the reduced quantity.
              if (this.isCancelTicket(doc.kot)) {
                this.fetchKOT().then(() => {
                  this.masonryLoading();
                });
              }
            },1500)
            localStorage.setItem("kot_time", doc.kot.time);
          });

          // New socket listener for KOT error alerts (delayed orders)
          socket.on(this.kot_error_channel, (doc) => {
            // Look up the matching KOT in the local array to get table/order info
            const matchingKot = this.kot.find(k => k.name === doc.kot);

            this.kotErrorAlert = {
              invoice: doc.invoice,
              tableortakeaway: matchingKot?.tableortakeaway || 'Table/Takeaway info unavailable',
              order_no: matchingKot?.order_no || 'N/A',
              timestamp: new Date().toLocaleTimeString()
            };
            this.showKotErrorAlert = true;
            // Auto-hide after 8 seconds
            setTimeout(() => {
              this.hideKotErrorAlert();
            }, 8000);
          });
        });
      })
      .catch((error) => {
        console.error("Authentication error:", error);
        this.showModal = true;
      });
    setInterval(this.updateTimeRemaining, 60000);
  },
  beforeDestroy() {
    window.removeEventListener("online", this.handleOnline);
    window.removeEventListener("offline", this.handleOffline);
    document.removeEventListener("click", this.hideAudioAlertMessage);
  },
  computed: {
    sortedKotItems() {
      return (kot) => {
        return kot.kot_items.sort((a, b) => a.serve_priority - b.serve_priority);
      };
    },
  },
};
</script>

