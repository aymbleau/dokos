import { useState } from 'react'
import { useFrappePostCall } from 'frappe-react-sdk'
import { useSWRConfig } from 'swr'
import { Badge } from '@/components/ui/badge'
import LinkFieldCombobox from '@/components/common/LinkFieldCombobox'
import _ from '@/lib/translate'
import { UnreconciledTransaction } from './utils'

type Props = {
    transaction: UnreconciledTransaction
}

/**
 * @dokos: the treasury category of a bank transaction, as seen by the cash flow forecast.
 *
 * Reconciling derives it from the vouchers (provenance "Accounting"); before that it is only
 * a guess from a rule, the bank category or the party. Picking a category here writes a Manual
 * allocation that survives every recomputation; clearing it goes back to the derived one.
 */
const PROVENANCE_LABELS: Record<string, string> = {
    Voucher: _('Accounting'),
    Rule: _('Rule'),
    'Bank Category': _('Bank category'),
    Party: _('Party default'),
    Manual: _('Manual'),
}

const CashFlowCategoryField = ({ transaction }: Props) => {
    const { mutate } = useSWRConfig()
    const { call, loading } = useFrappePostCall('erpnext.accounts.cash_flow_forecast.api.set_cash_flow_allocation')
    const [value, setValue] = useState(transaction.cash_flow_category ?? '')
    const [provenance, setProvenance] = useState(transaction.cash_flow_provenance ?? '')

    const onChange = (category: string) => {
        setValue(category)
        call({ bank_transaction: transaction.name, category: category || null }).then((response: any) => {
            const result = response?.message ?? response
            setValue(result?.cash_flow_category ?? '')
            setProvenance(result?.cash_flow_provenance ?? '')
            // the transaction lists carry the category: refresh every reconciliation query
            mutate((key) => typeof key === 'string' && key.startsWith('bank-reconciliation-'))
        })
    }

    return (
        <div className='flex flex-col gap-1'>
            <span className='text-sm text-ink-gray-5'>{_('Cash flow category')}</span>
            <div className='flex items-center gap-2'>
                <div className='flex-1'>
                    <LinkFieldCombobox
                        doctype='Cash Flow Category'
                        filters={[['is_group', '=', 0], ['disabled', '=', 0]]}
                        value={value}
                        onChange={onChange}
                        disabled={loading}
                        placeholder={_('Uncategorised')}
                    />
                </div>
                {provenance ? (
                    <Badge variant='subtle' theme={provenance === 'Voucher' ? 'green' : provenance === 'Manual' ? 'blue' : 'amber'} title={_('Where this category comes from')}>
                        {PROVENANCE_LABELS[provenance] ?? provenance}
                    </Badge>
                ) : null}
            </div>
        </div>
    )
}

export default CashFlowCategoryField
